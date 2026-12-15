"""Routes: AI operations and tools."""

from fastapi import HTTPException, status

from marvin.schemas.group.ai_execution import AIExecutionRead, AIOperationExecuteRequest, AIToolInvokeRequest
from marvin.services.ai.agents import ROUTER_SLUG
from marvin.services.ai.runs.access import RunAccess

from .operations_router import router


class OperationRoutes(RunAccess):
    """The operation and tool catalogue, and running one."""

    # ── Operations catalogue ───────────────────────────────────────────

    @router.get("/operations", summary="List AI Operations")
    def list_operations(self) -> list[dict]:
        """Return all registered system operations and their schemas."""
        from marvin.services.ai.operations import list_operations

        return [op.info() for op in list_operations()]

    @router.get("/operations/{slug}", summary="Get AI Operation")
    def get_operation(self, slug: str) -> dict:
        from marvin.services.ai.operations import get_operation

        try:
            return get_operation(slug).info()
        except KeyError:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Operation '{slug}' not found.") from None

    # ── Tools catalogue + generic execution (projected to MarvinMCP) ───

    @router.get("/tools", summary="List AI Tools")
    def list_tools(self) -> list[dict]:
        """Return the core tool registry specs projectable to MCP, filtered by the user's role.

        Mirror of `list_operations`: MarvinMCP reads this to auto-project each tool. A tool is
        listed only when it declares the `mcp` source and the caller meets its min_role.
        """
        # MarvinMCP's direct calls follow Marvin's permission matrix (see `invoke_tool`), so what it
        # blocks isn't advertised. An "Ask first" tool stays listed: calling it says where it can run.
        from marvin.services.ai.tool_gateway import visible_tools

        return [t.info() for t in visible_tools(self.session, self.group_id, self.user)]

    @router.get("/agent/tools", summary="List the agent's bound tools")
    def list_agent_tools(self) -> list[dict]:
        """The tool surface the `/agent` loop actually binds for THIS caller — so the UI can show
        "what can Marvin reach right now" honestly.

        Unlike `/tools` (the MCP projection), this is the live agent catalogue: built-in registry
        tools + `compose_entry` + allowlisted external MCP tools (only when the `external_mcp_enabled`
        master switch is on), all role-filtered. External tools are named `mcp__<server>__<tool>`;
        we surface `source` and the originating server so the UI can group them. No tool is called —
        this only reads names/descriptions off the bound tools (external servers are queried live for
        their tool list, so an unreachable server is simply omitted).

        Bound exactly as the bubble's Marvin binds them — through Marvin's permission matrix at the
        caller's role, on a run that can park — so blocked tools are absent and `asksFirst` marks the
        ones that pause for the user's approval.
        """
        spec = self._agent_or_404(ROUTER_SLUG)
        catalog: list[dict] = []
        for t in self._build_agent_tools(provider=None, agent=spec, park_allowed=True):
            external = t.name.startswith("mcp__")
            server = None
            if external:
                # description is "[Server Name] <desc>"; recover the label for grouping.
                desc = t.description or ""
                if desc.startswith("[") and "]" in desc:
                    server = desc[1 : desc.index("]")]
            catalog.append(
                {
                    "name": t.name,
                    "description": t.description,
                    "source": "external" if external else "builtin",
                    "server": server,
                    "category": t.category or None,
                    "asksFirst": bool(t.requires_approval),
                }
            )
        return catalog

    @router.post("/tools/{name}/invoke", summary="Invoke an AI Tool")
    def invoke_tool(self, name: str, body: AIToolInvokeRequest) -> dict:
        """Generic execution endpoint every projected registry tool routes through.

        Role-gates, checks the invocation source (tool's declared sources ∩ workspace policy),
        builds a ToolContext, then calls the tool's handler with the raw `args` and returns the
        JSON result. A provider is attached best-effort so tools that need one (semantic search)
        can use it; tools that don't simply ignore it.
        """
        # Every gate (role, source, Marvin's permission matrix, AI budget, bulk writes) lives in the shared
        # gateway, which the remote MCP server goes through too.
        from marvin.services.ai.tool_gateway import invoke_unattended

        return invoke_unattended(self.session, self.group_id, self.user, name, body.args, source=body.source, logger=self.logger)

    # ── Execute ────────────────────────────────────────────────────────

    @router.post("/operations/{slug}/execute", response_model=AIExecutionRead, summary="Execute AI Operation")
    def execute_operation(self, slug: str, body: AIOperationExecuteRequest) -> AIExecutionRead:
        from marvin.services.ai.factory import AIDisabledError, get_workspace_ai_provider
        from marvin.services.ai.operations import get_operation

        # Load and validate operation
        try:
            operation = get_operation(slug)
        except KeyError:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Operation '{slug}' not found.") from None

        # Permission check
        self._require_role(operation.min_role, "Insufficient role for this operation.")

        # Invocation-source gate: operation's declared sources ∩ workspace policy.
        body.source = self._check_invocation_source(body.source, operation.invocation_sources)

        # Budget check from workspace settings
        self._check_budget()

        # Resolve provider
        try:
            provider = get_workspace_ai_provider(self.session, self.group_id)
        except AIDisabledError as e:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e)) from e
        except Exception as e:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=f"AI provider error: {e}") from e

        # Determine model
        model = body.model_override or self._default_model()
        if not model:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No model configured. Set a default model on the provider.")

        # Validate the selected model can satisfy the operation's capability requirements (§7)
        self._validate_model_capabilities(operation, model)

        # Accept either a UUID or a slug for entity_id — MCP/CLI callers work in slugs.
        entity_id = self._resolve_entity_id(body.entity_type, body.entity_id)

        # Build context via ContextBuilder
        from marvin.services.ai.context import ContextBuilder

        builder = ContextBuilder(self.session, self.group_id).with_site_settings().with_variables()
        if body.entity_type == "entry" and entity_id:
            builder.with_entry(entity_id).with_assets(entity_id).with_resources(entity_id)
        elif body.entity_type == "asset" and entity_id:
            builder.with_asset(entity_id)
        elif body.entity_type == "resource" and entity_id:
            builder.with_resource(entity_id)
        elif body.entity_type == "form_submission" and entity_id:
            builder.with_form_submission(entity_id)
        # Vision operations need the raw image bytes loaded into context; an op that merely benefits
        # from seeing an image asset (generate-tags) gets them when the model can see.
        if operation.requires_vision or (
            body.entity_type == "asset" and getattr(operation, "sees_asset_image", False) and self._model_sees_images(model)
        ):
            builder.with_asset_images()
        # RAG operations retrieve semantically-similar workspace chunks for the question.
        if getattr(operation, "requires_retrieval", False):
            from marvin.core.config import get_app_settings
            from marvin.services.ai.embeddings import embedder_for
            from marvin.services.ai.embeddings_registry import indexable_types

            embedder, emb_model = embedder_for(provider)
            query = body.input.get("question") or body.input.get("query") or ""
            if emb_model:
                top_k = getattr(get_app_settings(), "AI_RAG_TOP_K", 5)
                builder.with_semantic_search(query, embedder, emb_model, limit=top_k, entity_types=indexable_types())
        ctx = builder.build()

        # Workspace logging policy: whether to persist inputs/outputs on the execution.
        log_inputs, log_outputs = self._logging_policy()

        def finish(parsed):
            # For retrieval ops, attach the actual sources (index → entity + title) so the UI can render clickable
            # citations. IDs come from context, not the model, so they're authoritative.
            if getattr(operation, "requires_retrieval", False) and ctx.retrieved:
                return {**(parsed or {}), "retrieved_sources": self._resolve_retrieved_sources(ctx.retrieved)}
            return parsed

        from marvin.services.ai.operations.execute import OperationFailed, run_operation

        try:
            run = run_operation(
                self.session, self.group_id, operation, slug=slug, op_input=body.input, ctx=ctx, provider=provider, model=model,
                source=body.source, user_id=self.user.id, entity_type=body.entity_type, entity_id=entity_id,
                log_inputs=log_inputs, log_outputs=log_outputs, finish=finish,
            )  # fmt: skip
        except OperationFailed as e:
            self._emit_ai_event(e.execution, "failed", str(e.cause))
            self._maybe_emit_quota(e.execution, str(e.cause))
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"AI call failed: {e.cause}") from e.cause
        execution, parsed = run.execution, run.parsed
        # Write-back: apply or stage the output onto the entity per approval_mode. Record the outcome — without it
        # a client cannot tell whether the entity was changed ("applied") or a suggestion is waiting ("staged"),
        # and so cannot report honestly to the user. Also makes the distinction auditable after the fact.
        if outcome := self._write_back(operation, body.entity_type, entity_id, parsed, execution.id):
            execution.metadata_json = {**(execution.metadata_json or {}), "writeback": outcome}
            self.session.commit()
        self.session.refresh(execution)
        self._emit_ai_event(execution, "completed", None)
        self._emit_budget_thresholds(execution)
        # The answer goes to the caller whatever the logging policy keeps: with output logging off the row stores none.
        return AIExecutionRead.model_validate(execution).model_copy(update={"output_json": parsed})

    def _resolve_retrieved_sources(self, retrieved: list[dict]) -> list[dict]:
        """Map retrieved chunks (in citation order) to their entity + resolved title.

        Thin wrapper over the shared helper (also used by the search_content tool handler)."""
        from marvin.services.ai.entity_resolve import resolve_retrieved_sources

        return resolve_retrieved_sources(self.session, retrieved)
