"""Routes: agent prompt preview."""

from marvin.schemas.group.agent import AgentDefinitionPreviewRequest, AgentPromptPreview, AgentPromptPreviewRequest, AgentToolCategory
from marvin.services.ai.runs.access import RunAccess
from marvin.services.ai.runs.prompting import _always_warning, _own_character

from .operations_router import router


class PromptPreviewRoutes(RunAccess):
    """The system prompt an agent would run with."""

    @router.post("/agents/preview-prompt", response_model=AgentPromptPreview, summary="Preview the system prompt of an agent not saved yet")
    def preview_new_agent_prompt(self, data: AgentDefinitionPreviewRequest) -> AgentPromptPreview:
        """As `/agents/{slug}/preview-prompt`, for the New form: `data` is the whole create payload, read as the
        saved agent would be. Nothing is stored; never calls a model."""
        from marvin.services.ai.agents import unsaved_spec

        self._require_preview_role()
        return self._prompt_preview(unsaved_spec(data.model_dump(exclude={"slug"}), (data.slug or "").strip().lower()))

    @router.post("/agents/{slug}/preview-prompt", response_model=AgentPromptPreview, summary="Preview the system prompt an agent runs with")
    def preview_agent_prompt(self, slug: str, data: AgentPromptPreviewRequest) -> AgentPromptPreview:
        """What a run of this agent sends the model as its system prompt, assembled by the run's own code, in
        labelled parts: the workspace preamble, the agent's instructions, the character and tone (with the rule
        for which wins), and who it may hand off to. `data` is the Edit form's unsaved values; anything left
        out is the stored agent's. Tools are bound as you would run it from the Ask page and only counted per
        category. Never calls a model.
        """
        self._require_preview_role()
        return self._prompt_preview(self._agent_with_overrides(self._agent_or_404(slug), data))

    def _require_preview_role(self) -> None:
        from marvin.services.ai.operations.base import ROLE_ADMIN

        self._require_role(ROLE_ADMIN, "ADMIN role or higher required to preview an agent's prompt.")

    def _prompt_preview(self, spec) -> AgentPromptPreview:
        """The preview of `spec`'s system prompt, built by the helpers a real run uses."""
        from marvin.services.ai import tones as t

        assistant_name, persona_prompt = self._persona()
        persona_prompt = _own_character(spec, persona_prompt)
        tones = self._tones()
        register = self._effective_register(None, spec)
        instructions = self._named_agent_instructions(spec, assistant_name)
        system = instructions + self._register_clause(register, persona_prompt)
        preamble = roster = ""
        playbooks_warning = None
        tools: list = []
        if spec.kind != "model":
            # No provider: binding only builds the tool list; nothing runs, so nothing reaches a model.
            tools, _ = self._bind_agent_tools(None, agent=spec, park_allowed=True)
            preamble, roster = self._system_frame({tool.name for tool in tools}, spec.slug, spec)
            playbooks_warning = _always_warning(self.session, self.group_id, spec)
            system = self._framed(system, preamble, roster)
        return AgentPromptPreview(
            system=system,
            tokens=t.estimate_tokens(system),
            kind=spec.kind,
            workspace=preamble,
            instructions=instructions,
            default_instructions=not spec.system_prompt,
            tone=t.preview(tones.resolve(register), persona_prompt),
            tone_source="agent" if spec.default_register and tones.get(spec.default_register) else "workspace",
            roster=roster,
            playbooks_warning=playbooks_warning,
            tool_count=len(tools),
            ask_first_count=sum(1 for tool in tools if getattr(tool, "requires_approval", False)),
            tool_categories=self._tool_categories(tools),
        )

    @staticmethod
    def _agent_with_overrides(spec, data: AgentPromptPreviewRequest):
        """`spec` with the form's unsaved values; a field sent as null keeps its stored value where null
        means nothing for it (name, kind, the toggles), and clears it where it does (instructions, tone)."""
        from dataclasses import replace

        changes = data.model_dump(exclude_unset=True)
        for key in ("name", "kind", "min_role", "enabled", "allow_writes", "sources"):
            if changes.get(key, ...) is None:
                del changes[key]
        for key in ("tool_allowlist", "sources", "suggestions"):
            if changes.get(key) is not None:
                changes[key] = tuple(changes[key])
        return replace(spec, **changes)

    @staticmethod
    def _tool_categories(tools: list) -> list[AgentToolCategory]:
        """Bound tools counted per permission-matrix category, in the matrix's order."""
        from collections import Counter

        from marvin.services.ai.tools.categories import CATEGORIES

        counts = Counter(tool.category or "other_write" for tool in tools)
        labels = {c.id: c.label for c in CATEGORIES}
        order = [c.id for c in CATEGORIES] + sorted(set(counts) - set(labels))
        return [AgentToolCategory(id=cid, label=labels.get(cid, cid), count=counts[cid]) for cid in order if counts[cid]]
