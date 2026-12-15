"""Looking up the agent a route or a run is about."""

from fastapi import HTTPException, status

from marvin.db.models.groups.agents import WorkspaceAgentModel
from marvin.schemas.group.agent import AgentRead
from marvin.schemas.group.ai_execution import AIAgentRequest


class AgentSpecs:
    """An agent by slug: its definition, its stored row, how it reads, and its limits."""

    # ── An agent's bubble character (services/ai/character.py; the workspace's is in AI settings) ──
    # Custom agents only: system agents are code, not rows, and `marvin` plays the workspace's character.

    def _character_store(self):
        from marvin.services.ai.character import WorkspaceAssetStore
        from marvin.services.assets.asset_storage_service import AssetStorageService

        return WorkspaceAssetStore(AssetStorageService.for_workspace(self.repos), self.group_id, self.user.id)

    def _agent_character(self, spec, packs: dict | None = None) -> dict | None:
        from marvin.services.ai.character import describe
        from marvin.services.ai.character_library import resolve

        return describe(resolve(self.session, spec.character, packs))

    def _tools_on_demand(self, agent_slug: str) -> bool:
        """Whether this run starts with the everyday tools and loads the rest on demand: an agent bound to every tool
        its role allows (no allowlist of its own), in a workspace that hasn't turned it off (AI Settings,
        `load_tools_on_demand`). An agent with its own short list keeps all of it loaded."""
        from marvin.services.ai.agents import resolve_agent
        from marvin.services.ai.budget import tools_on_demand_enabled

        spec = resolve_agent(self.session, self.group_id, agent_slug)
        return spec is not None and spec.tool_allowlist is None and tools_on_demand_enabled(self.session, self.group_id)

    def _agent_max_steps(self, body: AIAgentRequest) -> int:
        from marvin.core.config import get_app_settings
        from marvin.services.ai.agent import DEFAULT_MAX_STEPS
        from marvin.services.ai.budget import agent_limit

        _app = get_app_settings()
        # A request may ask for its own budget; otherwise the workspace's (AI Settings), else the platform's.
        configured = int(body.max_steps or agent_limit(self.session, self.group_id, "agent_max_steps") or DEFAULT_MAX_STEPS)
        return max(1, min(configured, _app.AI_AGENT_MAX_STEPS_CAP))

    def _agent_or_404(self, slug: str):
        from marvin.services.ai.agents import resolve_agent

        spec = resolve_agent(self.session, self.group_id, slug)
        if spec is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"No agent '{slug}'.")
        return spec

    def _matrix_agent_or_404(self, slug: str):
        """`_agent_or_404`, plus the External assistants holder: it has a matrix to read and edit but is no agent
        (never listed, never run), so only the matrix routes resolve it."""
        from marvin.schemas.group.agent import EXTERNAL_SLUG
        from marvin.services.ai.agents import external_agent

        if (slug or "").strip().lower() == EXTERNAL_SLUG:
            return external_agent(self.session, self.group_id)
        return self._agent_or_404(slug)

    def _agent_row_or_404(self, slug: str) -> WorkspaceAgentModel:
        from marvin.schemas.group.agent import SYSTEM_AGENT_SLUGS

        slug = (slug or "").strip().lower()
        if slug in SYSTEM_AGENT_SLUGS:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"'{slug}' is a built-in agent and cannot be edited.")
        row = self.session.query(WorkspaceAgentModel).filter_by(group_id=self.group_id, slug=slug).first()
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"No agent '{slug}'.")
        return row

    @staticmethod
    def _agent_read(spec, character: dict | None = None) -> AgentRead:
        return AgentRead(
            id=spec.id,
            slug=spec.slug,
            name=spec.name,
            description=spec.description,
            kind=spec.kind,
            system_prompt=spec.system_prompt,
            model_override=spec.model_override,
            tool_allowlist=list(spec.tool_allowlist) if spec.tool_allowlist is not None else None,
            default_register=spec.default_register,
            min_role=spec.min_role,
            sources=list(spec.sources),
            enabled=spec.enabled,
            allow_writes=spec.allow_writes,
            tool_policy=dict(spec.tool_policy) if spec.tool_policy else None,
            icon=spec.icon,
            suggestions=list(spec.suggestions) if spec.suggestions else None,
            handoff_hint=spec.handoff_hint,
            is_system=spec.is_system,
            tool_policy_overridden=spec.tool_policy_overridden,
            character=character,
            persona_prompt=spec.persona_prompt,
            bubble_lines=spec.bubble_lines,
            bubble_lines_source=spec.bubble_lines_source,
            mood=spec.mood,
            playbooks=spec.playbooks,
            check_work=spec.check_work,
        )
