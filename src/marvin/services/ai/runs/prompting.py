"""What a run's system prompt is made of."""

from fastapi import HTTPException, status

from marvin.db.models.groups.ai_settings import WorkspaceAISettingsModel


def _own_character(spec, workspace_persona: str) -> str:
    """The Character a named agent speaks with: its own when it has one, else the workspace's."""
    return spec.persona_prompt or workspace_persona


def _always_warning(session, group_id, spec) -> str | None:
    from marvin.services.playbooks import PlaybookScope, always_playbooks, always_warning

    return always_warning(always_playbooks(session, group_id, PlaybookScope.of(spec.playbooks)))


class RunPrompt:
    """The system prompt: persona, tone, instructions, playbooks and the work check."""

    @staticmethod
    def _default_agent_system_prompt(assistant_name: str) -> str:
        return (
            f"You are {assistant_name}, the assistant for this headless CMS workspace. Use the provided tools to "
            "search, browse, and (only when asked) author content. Prefer tools over guessing and ground "
            "your answer in what they return. To answer what EXISTS in the workspace — the tag vocabulary, "
            "resources, entry types, collections, workflows — call the matching list tool (list_tags, "
            "list_resources, list_entry_types, list_collections, list_workflows), or workspace_overview for the "
            "whole inventory (its `structure` block names every workflow, scheduled task, webhook, integration, MCP server and agent). "
            "Reserve search_content for finding content by MEANING; it is "
            "semantic, so it surfaces items that merely mention a word and must not be used to enumerate a "
            "vocabulary (asking it 'what tags exist' returns content, not tags). Before proposing or attaching "
            "tags, resources, or assets, first discover what already exists — call list_tags (then search_content "
            "for related content) — and REUSE the matches that fit each item; only create something new when nothing fits. To author, "
            "use compose_entry for a NEW entry and revise_entry to "
            "change an EXISTING one (never recreate). Authoring creates a DRAFT for human review — never claim "
            "anything is published. When a request could reasonably map to two different tools or readings — "
            "e.g. enumerate a vocabulary vs. find content by meaning — answer the most likely one, then add ONE "
            "short line offering the alternative (what you would do differently and how to ask for it). Do this "
            "only when the reading is genuinely forked; never append a 'did you mean…' to an unambiguous request. "
            "Be concise."
        )

    def _named_agent_instructions(self, spec, assistant_name: str) -> str:
        """A named agent's own part of its system prompt: its instructions, else its kind's default. The
        character/tone section follows it; a persona run then frames both (`_system_frame`)."""
        from marvin.services.ai.agents import model_agent_system_prompt

        name = assistant_name if spec.is_system else spec.name
        if spec.kind == "model":
            return spec.system_prompt or model_agent_system_prompt(name, router_name=assistant_name)
        return spec.system_prompt or self._default_agent_system_prompt(name)

    def _system_frame(self, tool_names: set[str], agent_slug: str, spec=None) -> tuple[str, str]:
        """(preamble, roster) around a persona run's own prompt. Environment facts come first — what "the
        RAG" means here and which of the bound tools answers which kind of question — then the catalog of
        Playbooks the agent may load (when it can load them and the workspace has any); the agents it may
        hand off or refer to come last ("" when it can do neither). The agent's Playbook settings (`spec`, else the stored
        agent `agent_slug`) narrow the catalog to its chosen set and put its "always load" Playbooks in full after it."""
        from marvin.services.ai.agents import list_agents, resolve_agent, roster_block, workspace_preamble
        from marvin.services.playbooks import PlaybookScope, frame_block

        preamble = workspace_preamble(self._workspace_name(), tool_names)
        spec = spec or resolve_agent(self.session, self.group_id, agent_slug)
        if playbooks := frame_block(self.session, self.group_id, PlaybookScope.of(getattr(spec, "playbooks", None)), tool_names):
            preamble += "\n\n" + playbooks
        roster = ""
        if "run_agent" in tool_names or "suggest_agent" in tool_names:
            specs = list_agents(self.session, self.group_id)
            roster = roster_block(specs, agent_slug, self._user_role(), "agent", can_handoff="run_agent" in tool_names)
        return preamble, roster

    @staticmethod
    def _asking(ctx, message: str | None):
        """The run's Playbook scope answering ``message``: manual-only Playbooks the message names may load."""
        from marvin.services.playbooks import PlaybookScope

        return (getattr(ctx, "playbooks", None) or PlaybookScope()).asking(message)

    def _thread_playbooks_block(self, thread, tool_names: set[str], scope=None) -> str:
        """The Playbooks this thread loaded on earlier turns, as a system-prompt section ("" when none): a loaded
        Playbook stays in effect for the whole conversation, though old tool results are not replayed to the model."""
        from marvin.services.playbooks import LOAD_TOOL, always_playbooks
        from marvin.services.playbooks.memory import reload_block

        if thread is None or LOAD_TOOL not in tool_names:
            return ""
        # An always-load Playbook is already in the frame in full: it appears once, there.
        always = {p.name for p in always_playbooks(self.session, self.group_id, scope)} if scope is not None else set()
        block = reload_block(self.session, self.group_id, thread, skip=always)
        return "\n\n" + block if block else ""

    @staticmethod
    def _framed(system: str, preamble: str, roster: str) -> str:
        framed = preamble + "\n\n" + system
        return framed + "\n\n" + roster if roster else framed

    def _workspace_name(self) -> str | None:
        from marvin.db.models.groups.groups import Groups

        group = self.session.query(Groups).filter(Groups.id == self.group_id).first()
        return getattr(group, "name", None)

    def _work_check(self, agent_slug: str, thread, ctx) -> dict:
        """`{"work_check": …}` for `run_agent_loop` when the run's agent has `check_work` on (services/ai/work_check.py),
        else nothing at all — off, the call (and the run) is exactly what it was."""
        from marvin.services.ai.work_check import for_run

        try:
            with self.session.no_autoflush:  # a lookup mid-run: don't flush what the run hasn't saved yet
                spec = self._agent_or_404(agent_slug)
        except HTTPException:
            return {}
        if not getattr(spec, "check_work", False):
            return {}
        return {"work_check": for_run(self.session, self.group_id, thread, getattr(ctx, "playbooks", None))}

    def _persona(self) -> tuple[str, str]:
        """(assistant_name, persona_prompt) from the workspace AI settings. A named agent with a Character of its
        own speaks with that instead (`_own_character`).

        Unset, the assistant is Marvin with Marvin's built-in voice — the "default voice" the AI settings
        page promises (see marvin.services.ai.persona). A workspace persona replaces it.
        """
        from marvin.services.ai.agents import agent_persona

        return agent_persona(self.session, self.group_id)

    # Tones. Persona and tone are DIFFERENT axes and must not share one knob:
    #   persona = the CHARACTER: who the assistant is and how it speaks (workspace-level, user-authored)
    #   tone    = how THIS call delivers its output (per-request, set by the caller); it wins on
    #             formality, length and mood where the two disagree
    # Asking for a review and getting it in character is the failure this separates. The only
    # reliable lever is to withhold the persona entirely — asking a model to compartmentalise
    # is advisory, and small models ignore it. The tones themselves (built-in + the workspace's
    # own) live in marvin.services.ai.tones; the wire name stays `register`.

    def _tones(self):
        from marvin.services.ai.tones import workspace_tones

        return workspace_tones(self.session.query(WorkspaceAISettingsModel).filter_by(group_id=self.group_id).first())

    def _effective_register(self, requested: str | None, spec) -> str:
        """The tone a named agent runs with: an explicit caller choice, else the agent's own, else the workspace's.

        "auto" from the caller is not a choice — the Ask page always sends one — so it must not override an
        agent configured as professional (a specialist would otherwise inherit the workspace persona). A slug
        that names no tone (deleted since) is skipped with a warning.
        """
        explicit = requested if requested and requested.lower() != "auto" else None
        return self._tones().resolve(explicit, spec.default_register).slug

    def _require_known_tone(self, slug: str | None) -> None:
        """422 unless `slug` (an agent's default tone) names a tone this workspace has; None = workspace default."""
        if slug and self._tones().get(slug) is None:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"No tone '{slug}' in this workspace.")

    def _default_register(self) -> str:
        """The workspace's default tone, or 'auto' when unset (or it names a tone that's gone)."""
        return self._tones().default.slug

    def _register_clause(self, register: str | None, persona_prompt: str, mood_line: str = "") -> str:
        """The character/tone section of a system prompt for the requested tone (unknown → workspace default → auto),
        with the Social Battery's line between the Character and the tone when there is one (`_mood_for_run`).

        Returns "" when there's nothing to say (a built-in that only places the character, with no persona set).
        """
        from marvin.services.ai.tones import tone_clause

        return tone_clause(self._tones().resolve(register), persona_prompt, mood_line)
