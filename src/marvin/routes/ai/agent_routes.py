"""Routes: the default agent run and agent definitions."""

from fastapi import HTTPException, status

from marvin.db.models.groups.agents import WorkspaceAgentModel
from marvin.db.models.groups.ai_settings import WorkspaceAISettingsModel
from marvin.schemas.group.agent import AgentCreate, AgentRead, AgentUpdate
from marvin.schemas.group.ai_execution import AIAgentRequest
from marvin.services.ai.agents import ROUTER_SLUG
from marvin.services.ai.runs.access import RunAccess

from .operations_router import router


def _agent_columns(data, values: dict) -> dict:
    """`values` (a create or update payload's fields) as the agent's columns store them: bubble lines cleaned
    and marked edited, mood settings only as far as they're set, a blank Character as none."""
    from marvin.services.ai.bubble_lines import SOURCE_EDITED, BubbleLinesError, clean_edited

    if "persona_prompt" in values:
        values["persona_prompt"] = (values["persona_prompt"] or "").strip() or None
    if "bubble_lines" in values:
        try:
            lines = clean_edited(values["bubble_lines"]) if values["bubble_lines"] else None
        except BubbleLinesError as e:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from None
        values["bubble_lines"] = lines
        values["bubble_lines_source"] = SOURCE_EDITED if lines else None
    if "mood" in values:
        values["mood"] = data.mood.stored() if data.mood else None
    if "playbooks" in values:
        values["playbooks"] = data.playbooks.stored() if data.playbooks else None
    if "check_work" in values:
        values["check_work"] = bool(values["check_work"])  # absent or null = off (the column is not nullable)
    return values


def _check_playbook_settings(session, group_id, settings: dict | None) -> None:
    """A 422 for Playbook settings that can't be kept (a fourth always-load, one outside the set, one that can't load by itself)."""
    from marvin.services.playbooks import PlaybookSettingsError, check_agent_settings

    try:
        check_agent_settings(session, group_id, settings)
    except PlaybookSettingsError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from None


class AgentRoutes(RunAccess):
    """The Marvin agent, and defining agents."""

    # ── Agent (tool-calling loop) ──────────────────────────────────────

    @router.post("/agent", summary="Run the Marvin agent (tool-calling loop)")
    def run_agent(self, body: AIAgentRequest) -> dict:
        """Run the default agent (`marvin`): an iterative tool-calling loop over Marvin's capabilities.

        Tools are Marvin's own read/authoring surfaces — search, browse, list types, compose a draft —
        plus AI operations and allow-listed external MCP tools. The model decides which to call; the
        loop runs them and feeds results back until it answers. Requires a tool-capable provider.
        Composing still creates an `inbox` draft for human review; the agent never publishes.
        Named agents (system or workspace-defined) run through `POST /agents/{slug}/run`.
        """
        from marvin.services.ai.operations.base import ROLE_AUTHOR

        # AUTHOR or higher — the default agent can create/modify content. (The named route lets a VIEWER run
        # Marvin with read tools; this URL keeps its own, stricter gate.)
        self._require_role(ROLE_AUTHOR, "AUTHOR role or higher required.")
        return self.run_named_agent(ROUTER_SLUG, body)

    # ── Agents (definable: system + workspace rows) ─────────────────────

    @router.get("/agents", response_model=list[AgentRead], summary="List agents (built-in + workspace-defined)")
    def list_agents(self) -> list[AgentRead]:
        from marvin.services.ai.agents import list_agents as _list

        packs: dict = {}  # agents sharing a library pack look it up once
        return [self._agent_read(spec, self._agent_character(spec, packs)) for spec in _list(self.session, self.group_id)]

    @router.get("/agents/catalog", summary="Tool catalog for the permission matrix (categories, tools, operations)")
    def agents_catalog(self) -> dict:
        from marvin.services.ai.tools.categories import CATEGORIES

        return {"categories": [c.__dict__ for c in CATEGORIES], "tools": self._catalog_with_mcp()}

    @router.get("/agents/runs/{run_id}/progress", summary="Live steps of an in-flight agent run (poll while the run POST is pending)")
    def agent_run_progress(self, run_id: str) -> dict:
        """`{status, events}` for a run started with `client_run_id`; 404 when unknown, expired, or not yours.

        Process-local (see services/ai/run_progress.py) — with several backend replicas a poll may miss;
        clients treat 404 as "no live steps", never as a failed run.
        """
        from marvin.services.ai import run_progress

        rid = run_progress.normalize_run_id(run_id)
        run = run_progress.get(rid, (self.group_id, self.user.id)) if rid else None
        if run is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such run (unknown, expired, or not yours).")
        return run.to_dict()

    @router.get("/agents/{slug}/permissions", summary="Effective permission matrix of an agent for the caller")
    def agent_permissions(self, slug: str) -> dict:
        from marvin.services.ai.agents import permission_matrix

        spec = self._matrix_agent_or_404(slug)
        role = self._user_role()
        return {
            "agent": spec.slug,
            "role": role,
            "allowWrites": spec.allow_writes,
            "overridden": spec.tool_policy_overridden,
            "rows": permission_matrix(spec, role, self._catalog_with_mcp()),
        }

    @router.get("/agents/{slug}", response_model=AgentRead, summary="Get an agent")
    def get_agent(self, slug: str) -> AgentRead:
        spec = self._matrix_agent_or_404(slug)
        return self._agent_read(spec, self._agent_character(spec))

    @router.post("/agents", response_model=AgentRead, status_code=status.HTTP_201_CREATED, summary="Define an agent")
    def create_agent(self, data: AgentCreate) -> AgentRead:
        from marvin.services.ai.agents import spec_from_row
        from marvin.services.ai.operations.base import ROLE_ADMIN

        self._require_role(ROLE_ADMIN, "ADMIN role or higher required to define agents.")
        exists = self.session.query(WorkspaceAgentModel).filter_by(group_id=self.group_id, slug=data.slug).first()
        if exists:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"An agent with slug '{data.slug}' already exists.")
        self._require_known_tone(data.default_register)
        columns = _agent_columns(data, data.model_dump())
        _check_playbook_settings(self.session, self.group_id, columns.get("playbooks"))
        row = WorkspaceAgentModel(session=self.session, group_id=self.group_id, created_by=self.user.id, **columns)
        self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        spec = spec_from_row(row)
        self._record_agent_change([f"agents.{spec.slug}"], f"Agent created: {spec.name}")
        return self._agent_read(spec, self._agent_character(spec))

    @router.patch("/agents/{slug}", response_model=AgentRead, summary="Update an agent")
    def update_agent(self, slug: str, data: AgentUpdate) -> AgentRead:
        from marvin.services.ai.agents import describe_policy_change, spec_from_row
        from marvin.services.ai.operations.base import ROLE_ADMIN

        self._require_role(ROLE_ADMIN, "ADMIN role or higher required to edit agents.")
        if self._is_builtin(slug):
            return self._update_builtin_agent(slug, data)
        row = self._agent_row_or_404(slug)
        self._require_known_tone(data.default_register)
        sent = _agent_columns(data, data.model_dump(exclude_unset=True))
        if "playbooks" in sent:
            _check_playbook_settings(self.session, self.group_id, sent["playbooks"])
        before = {k: getattr(row, k) for k in sent}
        for k, v in sent.items():
            setattr(row, k, v)
        self.session.commit()
        self.session.refresh(row)
        spec = spec_from_row(row)
        policy_change = describe_policy_change(before.get("tool_policy"), row.tool_policy) if "tool_policy" in sent else []
        changed = [k for k in sent if (bool(policy_change) if k == "tool_policy" else before[k] != getattr(row, k))]
        if changed:
            self._record_agent_change([f"agents.{spec.slug}.{k}" for k in changed], self._agent_edit_message(spec.name, changed, policy_change))
        return self._agent_read(spec, self._agent_character(spec))

    @router.delete("/agents/{slug}/tool-policy", response_model=AgentRead, summary="Reset an agent's permission matrix to its default")
    def reset_agent_tool_policy(self, slug: str) -> AgentRead:
        """Drop every matrix override: a built-in agent goes back to its code matrix, a workspace agent to the
        defaults its Allow writes setting gives. ADMIN+."""
        from marvin.services.ai.agents import spec_from_row
        from marvin.services.ai.operations.base import ROLE_ADMIN

        self._require_role(ROLE_ADMIN, "ADMIN role or higher required to edit agents.")
        if self._is_builtin(slug):
            return self._save_builtin_policy(self._builtin_with_matrix(slug), None, reset=True)
        row = self._agent_row_or_404(slug)
        before = row.tool_policy
        row.tool_policy = None
        self.session.commit()
        self.session.refresh(row)
        spec = spec_from_row(row)
        self._record_policy_change(spec, before, None, reset=True)
        return self._agent_read(spec, self._agent_character(spec))

    # ── Agent edits are workspace settings changes: the Event Log records who changed which agent ──

    def _record_agent_change(self, changed_fields: list[str], message: str) -> None:
        """Record an agent edit as `workspace_settings_changed` (`agents.<slug>[.<field>]`), the actor the user.
        The site-rebuild listener skips it: no site renders an agent (UNSEEN_SETTINGS)."""
        from marvin.services.event_bus_service.event_types import EventOperation, EventTypes, EventWorkspaceSettingsData

        self.event_bus.dispatch(
            integration_id="ai_agents",
            group_id=self.group_id,
            event_type=EventTypes.workspace_settings_changed,
            document_data=EventWorkspaceSettingsData(
                operation=EventOperation.update,
                workspace_id=self.group_id,
                changed_fields=changed_fields,
            ),
            message=message,
            user_id=self.user.id,
            entity_id=self.group_id,
            entity_type="workspace",
        )

    def _record_policy_change(self, spec, before: dict | None, after: dict | None, *, reset: bool = False) -> None:
        """Record a permission-matrix edit ("Agent permissions changed: Marvin — Automation: run allow"); one
        that changes no entry records nothing."""
        from marvin.services.ai.agents import describe_policy_change

        change = describe_policy_change(before, after)
        if change:
            verb = "reset to default" if reset else "changed"
            self._record_agent_change([f"agents.{spec.slug}.tool_policy"], f"Agent permissions {verb}: {spec.name} — {', '.join(change)}")

    @staticmethod
    def _agent_edit_message(name: str, changed: list[str], policy_change: list[str]) -> str:
        """The Event Log line for a custom agent's edit, e.g. 'Agent changed: Writer — system prompt, model override;
        permissions: Automation: run allow', or just the permissions line when only the matrix changed."""
        if policy_change and changed == ["tool_policy"]:
            return f"Agent permissions changed: {name} — {', '.join(policy_change)}"
        message = f"Agent changed: {name} — {', '.join(k.replace('_', ' ') for k in changed if k != 'tool_policy')}"
        return f"{message}; permissions: {', '.join(policy_change)}" if policy_change else message

    # ── A built-in agent's permission matrix: the one thing a workspace may change about it ──
    # Stored per workspace on its AI settings row (`agent_tool_policies`) and merged over the code default by
    # `agents.resolve_agent`, so every surface that runs the agent sees it.

    @staticmethod
    def _is_builtin(slug: str) -> bool:
        from marvin.schemas.group.agent import RESERVED_AGENT_SLUGS

        return (slug or "").strip().lower() in RESERVED_AGENT_SLUGS

    def _builtin_with_matrix(self, slug: str):
        """The built-in agent `slug` (or the External assistants holder), or a 400 when it has no matrix to
        change (`chat` binds no tools)."""
        from marvin.services.ai.agents import POLICY_SLUGS

        spec = self._matrix_agent_or_404(slug)
        if spec.slug not in POLICY_SLUGS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"'{spec.slug}' is a built-in agent with no tools, so it has no permission matrix to change.",
            )
        return spec

    def _update_builtin_agent(self, slug: str, data: AgentUpdate) -> AgentRead:
        """PATCH on a built-in: `tool_policy` only (null = back to the code default); anything else is a 400."""
        spec = self._builtin_with_matrix(slug)
        fixed = sorted(data.model_fields_set - {"tool_policy"})
        if fixed or "tool_policy" not in data.model_fields_set:
            listed = f" ({', '.join(fixed)} sent)" if fixed else ""
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"'{spec.slug}' is a built-in agent: only its permission matrix (tool_policy) can be changed; "
                    f"its name, instructions, model and other settings are fixed{listed}."
                ),
            )
        return self._save_builtin_policy(spec, data.tool_policy)

    def _save_builtin_policy(self, spec, policy: dict | None, *, reset: bool = False) -> AgentRead:
        from marvin.services.ai.agents import with_builtin_override

        before = spec.tool_policy  # the effective matrix: code default with any override merged over it
        row = self.session.query(WorkspaceAISettingsModel).filter_by(group_id=self.group_id).first()
        if row is None and policy:
            row = WorkspaceAISettingsModel(session=self.session, group_id=self.group_id)
            self.session.add(row)
        if row is not None:
            row.agent_tool_policies = with_builtin_override(row, spec.slug, policy)
            self.session.commit()
        spec = self._matrix_agent_or_404(spec.slug)
        self._record_policy_change(spec, before, spec.tool_policy, reset=reset)
        return self._agent_read(spec, self._agent_character(spec))

    @router.delete("/agents/{slug}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete an agent")
    def delete_agent(self, slug: str) -> None:
        from marvin.services.ai.operations.base import ROLE_ADMIN

        self._require_role(ROLE_ADMIN, "ADMIN role or higher required to delete agents.")
        row = self._agent_row_or_404(slug)
        character, slug, name = row.character, row.slug, row.name
        self.session.delete(row)
        self.session.commit()
        self._record_agent_change([f"agents.{slug}"], f"Agent deleted: {name}")
        if character:
            from marvin.services.ai.character import delete_character_files

            delete_character_files(self._character_store(), character)
