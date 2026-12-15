"""Binding registry, operation and external MCP tools to a run."""

from fastapi import HTTPException

from marvin.db.models.groups.ai_settings import WorkspaceAISettingsModel
from marvin.services.ai.executions import link_child_execution


class ToolBinding:
    """The tools an agent is offered and how each call is carried out."""

    @staticmethod
    def _restrict_tools(tools: list, agent, role: int, *, park_allowed: bool = False) -> list:
        """Apply an agent's allowlist, permission matrix and write policy to the bound toolset.

        Every bound tool carries a category (registry tools by name, AI operations `ai_ops`,
        external MCP `mcp`); `resolve_policy` decides per tool and never lets a write through to a
        caller below AUTHOR, whatever the matrix says. An "ask first" tool is kept — flagged
        `requires_approval` — only when the run can park (`park_allowed`); otherwise it is dropped,
        as if blocked.
        """
        from marvin.services.ai.agents import POLICY_ALLOW, POLICY_ASK, resolve_policy

        kept = []
        for t in tools:
            decision = resolve_policy(agent, t.name, t.category or "other_write", role)[0]
            if decision == POLICY_ALLOW:
                kept.append(t)
            elif decision == POLICY_ASK and park_allowed:
                t.requires_approval = True
                kept.append(t)
        return kept

    def _catalog_with_mcp(self) -> list[dict]:
        """The registry catalog plus the MCP tools discovered right now, so the matrix can show and
        override real `mcp__server__tool` names rather than a blind category row."""
        from marvin.services.ai.agents import catalog_tools
        from marvin.services.ai.operations.base import ROLE_VIEWER

        catalog = catalog_tools()
        for t in self._external_mcp_tools():
            catalog.append(
                {
                    "name": t.name,
                    "category": t.category,
                    "description": t.description,
                    "kind": "mcp",
                    "readOnly": t.category == "mcp_read",
                    "minRole": ROLE_VIEWER,
                }
            )
        return catalog

    @staticmethod
    def _handoff_max_depth() -> int:
        """AI_HANDOFF_MAX_DEPTH: how many hand-offs may nest (1 = Marvin → specialist, no further)."""
        from marvin.core.config import get_app_settings

        return max(0, int(getattr(get_app_settings(), "AI_HANDOFF_MAX_DEPTH", 1) or 0))

    def _build_agent_tools(self, provider, agent=None, *, park_allowed: bool = False) -> list:
        """The bound toolset alone (see `_bind_agent_tools`)."""
        return self._bind_agent_tools(provider, agent=agent, park_allowed=park_allowed)[0]

    def _bind_agent_tools(self, provider, agent=None, *, depth: int = 0, park_allowed: bool = False) -> tuple:
        """Bind the agent's in-process toolset: the core tool registry + the AI operations.

        Returns `(tools, ctx)` — the ToolContext is shared by every bound registry tool, so the run can
        hang its hand-off delegate on it and read the referrals back. `depth` > 0 is a delegated child
        run: it binds `run_agent` only while `depth` is below AI_HANDOFF_MAX_DEPTH (default 1: a
        specialist never hands off further and gets `suggest_agent` only). `park_allowed` is whether
        the run has a thread to pause on — a specialist's thread counts (its ask is carried up to the
        conversation that handed off, slice C2).

        Each registry ToolSpec reachable from the "agent" source and allowed for this user's role
        becomes an AgentTool whose run() calls the spec's handler with a ToolContext (direct DB
        handlers — reads + link writes + authoring via compose_entry/revise_entry). Then every AI
        *operation* allowed for the agent (generate-summary/tags, improve-writing, …) is bound too, so
        Chat has parity with MCP's marvin_op_* surface — an operation is an LLM generation (curated
        prompt + write-back), not a direct handler. Finally, allowlisted external MCP tools.
        """
        import json

        from marvin.services.ai.agent import AgentTool
        from marvin.services.ai.tools import ToolContext, bulk_writes, list_tools
        from marvin.services.ai.tools.categories import category_of
        from marvin.services.playbooks import PlaybookScope

        ctx = ToolContext(
            session=self.session,
            group_id=self.group_id,
            user=self.user,
            provider=provider,
            logger=self.logger,
            depth=depth,
            source="agent",
            playbooks=PlaybookScope.of(agent.playbooks) if agent is not None else None,
        )
        role = self._user_role()
        can_park = park_allowed
        can_handoff = depth < self._handoff_max_depth()

        tools: list = []
        for spec in list_tools():
            if "agent" not in spec.sources or role < spec.min_role or (not can_handoff and spec.name == "run_agent"):
                continue
            # A big bulk write asks first even where the policy allows it outright — or, with no
            # thread to park on, is refused (tools/bulk_writes.py).
            run, approval_check = bulk_writes.bind(spec, ctx, can_park=can_park)
            tools.append(
                AgentTool(
                    name=spec.name,
                    description=spec.description,
                    input_schema=spec.input_schema,
                    run=run,
                    category=category_of(spec.name, read_only=spec.read_only),
                    approval_check=approval_check,
                )
            )

        # compose_entry / revise_entry now come from the registry (builtins_authoring, shared
        # AuthoringService) and are bound by the loop above — no hand-wiring here.

        # Bind AI operations (generate-summary/tags, improve-writing, describe-image, …) as agent
        # tools too, so Chat has parity with MCP's marvin_op_* surface. Each runs through the shared
        # execute path (curated prompt + output schema + write-back), gated by its own agent source +
        # min_role. Unlike a registry tool (a direct DB handler), an operation is an LLM generation.
        from marvin.schemas.group.ai_execution import AIOperationExecuteRequest
        from marvin.services.ai.operations import list_operations

        def _make_op_run(op_slug: str):
            def run(args: dict) -> str:
                try:
                    res = self.execute_operation(
                        op_slug,
                        AIOperationExecuteRequest(
                            entity_type=(args.get("entity_type") or "entry"),
                            entity_id=args.get("entity_id"),
                            input=args.get("input") or {},
                            source="agent",
                        ),
                    )
                except HTTPException as e:
                    return json.dumps({"error": e.detail})
                except Exception as e:  # noqa: BLE001 — surface to the model, never raise into the loop
                    return json.dumps({"error": str(e)})
                link_child_execution(self.session, res.id, ctx.execution_id)
                return json.dumps({"status": res.status, "output": res.output_json, "error": res.error_message})

            return run

        for op in list_operations():
            if "agent" not in op.invocation_sources or role < op.min_role:
                continue
            tools.append(
                AgentTool(
                    name=op.slug.replace("-", "_"),
                    description=f"AI operation — {op.description} (LLM generation with curated prompt + write-back; slug '{op.slug}').",
                    input_schema={
                        "type": "object",
                        "properties": {
                            "entity_id": {
                                "type": "string",
                                "description": "id or slug of the entry/asset/resource to run on "
                                "(omit for ops that don't target one, e.g. answer-workspace-question)",
                            },
                            "entity_type": {"type": "string", "description": "entry | asset | resource (default entry)"},
                            "input": op.input_schema or {"type": "object", "properties": {}},
                        },
                    },
                    run=_make_op_run(op.slug),
                    category="ai_ops",
                )
            )

        # Growth plane: allowlisted tools from the workspace's enabled external MCP servers.
        tools.extend(self._external_mcp_tools())
        if agent is None:
            return tools, ctx
        return self._restrict_tools(tools, agent, role, park_allowed=can_park), ctx

    def _external_mcp_tools(self) -> list:
        """Load allowlisted tools from the workspace's ENABLED external MCP servers as AgentTools.

        Gated by the `external_mcp_enabled` master switch. Deny-by-default: only tools named in a
        server's `allowed_tools` are exposed, prefixed `mcp__<serverslug>__<tool>` to avoid
        collisions. A server that's unreachable or errors is skipped (logged), never fatal to the
        agent; a tool call that fails is surfaced to the model as a JSON error, not raised.
        """
        import json
        import re

        settings = self.session.query(WorkspaceAISettingsModel).filter_by(group_id=self.group_id).first()
        if not settings or not getattr(settings, "external_mcp_enabled", False):
            return []

        from marvin.core.config import get_app_settings
        from marvin.db.models.groups.mcp_servers import WorkspaceMcpServerModel
        from marvin.services.ai import mcp_client
        from marvin.services.ai.agent import AgentTool
        from marvin.services.ai.tools.categories import category_of

        app = get_app_settings()
        servers = self.session.query(WorkspaceMcpServerModel).filter_by(group_id=self.group_id, enabled=True).all()
        tools: list = []
        for server in servers:
            allow = set(server.allowed_tools or [])
            if not allow:
                continue  # deny-by-default: nothing allowlisted → expose nothing
            try:
                available = mcp_client.list_server_tools(server, timeout=10.0)
            except Exception as e:
                self.logger.warning("external MCP '%s' tools/list failed: %s", server.slug, e)
                continue
            prefix = re.sub(r"[^a-zA-Z0-9]+", "_", server.slug)
            for t in available:
                if t.name not in allow:
                    continue

                def _run(args, s=server, tn=t.name):
                    try:
                        text, _is_error = mcp_client.call_server_tool(s, tn, args or {}, timeout=app.MCP_TOOL_TIMEOUT_SECONDS)
                    except Exception as e:  # unreachable/timeout — non-fatal, surfaced to the model
                        self.logger.warning("external MCP '%s' tool %s failed: %s", s.slug, tn, e)
                        return json.dumps({"error": str(e)})
                    return mcp_client.clip_result(text, app.MCP_TOOL_RESULT_MAX_CHARS) if text else json.dumps({"error": "empty result"})

                tools.append(
                    AgentTool(
                        name=f"mcp__{prefix}__{t.name}"[:64],
                        description=f"[{server.name}] {t.description}".strip(),
                        input_schema=t.input_schema or {"type": "object", "properties": {}},
                        run=_run,
                        # the server's own hints place the tool: read-only → a read row, destructive → its own row
                        category=category_of(f"mcp__{prefix}__{t.name}", read_only=t.read_only, destructive=t.destructive),
                    )
                )
        return tools
