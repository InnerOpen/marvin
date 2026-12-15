"""Routes: compose and revise an entry."""

from fastapi import HTTPException, status

from marvin.schemas.group.ai_execution import AIComposeEntryRequest, AIReviseEntryRequest
from marvin.services.ai.runs.access import RunAccess
from marvin.services.ui_links import entry_edit_url, entry_review_link

from .operations_router import router


class ComposeRoutes(RunAccess):
    """Draft a new entry, or revise one."""

    # ── Compose (schema-driven draft generation) ───────────────────────

    @router.post("/compose-entry", summary="Compose a draft entry from a brief")
    def compose_entry(self, body: AIComposeEntryRequest) -> dict:
        """Generate a DRAFT entry of `entry_type` from a brief (+ optional images).

        The entry type's field schema IS the LLM output schema, so the model returns exactly
        the fields a valid entry needs. The result lands as status='inbox' for review — the
        caller (Marvin / MCP / UI) decides whether to publish, which fires the usual pipeline.
        """

        from marvin.schemas.platform.entry_type_schema import EntryTypeSchemaDefinition
        from marvin.services.ai.operations.base import ROLE_AUTHOR

        # AUTHOR or higher — composing creates content.
        self._require_role(ROLE_AUTHOR, "AUTHOR role or higher required.")

        # Compose is an authoring verb: reachable from the editor, MCP, the agent, and the API
        # (not forms/scheduled). Gated against the workspace invocation_sources policy.
        body.source = self._check_invocation_source(body.source, ("editor", "mcp", "agent", "api"))

        # Resolve entry type by slug (workspace or system), then by id.
        from marvin.services.entries.type_lookup import find_entry_type

        entry_type = find_entry_type(self.session, self.group_id, body.entry_type)
        if not entry_type:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Entry type '{body.entry_type}' not found.")

        schema_def = EntryTypeSchemaDefinition.model_validate(entry_type.schema_json or {})
        # Assign asset roles from the recipe (hero → first) so rendering (getFeaturedAsset) lights up.
        from marvin.services.ai.authoring import AuthoringService

        asset_attachments = AuthoringService.recipe_asset_attachments(body.asset_ids or [], entry_type)

        # Degrade gracefully: if AI is off or unconfigured, still create a blank
        # skeleton draft of this type so the flow works "at a very dumb level".
        provider = self._configured_provider()
        model = (body.model_override or self._default_model()) if provider else None
        if not provider or not model:
            return self._compose_skeleton(body, entry_type, schema_def, asset_attachments)

        self._check_budget()

        # Author through the shared service (same brain the agent's compose_entry tool uses).
        from marvin.services.ai.authoring import AuthoringService

        service = AuthoringService(
            self.session,
            self.group_id,
            self.user,
            provider,
            model,
            event_bus=self.event_bus,
            logger=self.logger,
        )
        try:
            result = service.compose(
                entry_type=entry_type,
                brief=body.brief,
                asset_ids=body.asset_ids or [],
                asset_attachments=asset_attachments,
                source=body.source,
                register=body.tone_register,
            )
        except HTTPException as he:
            if service.last_execution is not None:
                self._emit_ai_event(service.last_execution, "failed", str(he.detail))
            raise
        except Exception as e:
            if service.last_execution is not None:
                self._emit_ai_event(service.last_execution, "failed", str(e))
                self._maybe_emit_quota(service.last_execution, str(e))
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"Compose failed: {e}") from e

        # The controller owns the ai_operation event surface + budget notifications.
        execution = service.last_execution
        self.session.refresh(execution)
        self._emit_ai_event(execution, "completed", None)
        self._emit_budget_thresholds(execution)
        return result

    @router.post("/revise-entry", summary="Revise an existing entry from an instruction")
    def revise_entry(self, body: AIReviseEntryRequest) -> dict:
        """Revise an EXISTING entry in place per an instruction — the counterpart to compose.

        Same shared AuthoringService, but it enriches an entry that already exists (e.g.
        "determine the tags and attach relevant resources", "tighten the summary") instead of
        authoring a new draft. Grounded on the workspace catalog so it reuses existing tags and
        resources rather than duplicating. Unlike compose there is no skeleton fallback — reworking
        an entry has no meaning without a model, so an unconfigured provider is a hard error.
        """
        import uuid

        from marvin.db.models.platform.entries import Entries
        from marvin.services.ai.operations.base import ROLE_AUTHOR

        # AUTHOR or higher — revising mutates content.
        self._require_role(ROLE_AUTHOR, "AUTHOR role or higher required.")

        # Same authoring surfaces as compose (editor / MCP / agent / API), gated by policy.
        body.source = self._check_invocation_source(body.source, ("editor", "mcp", "agent", "api"))

        # Resolve the entry (workspace-scoped) by slug then id.
        entry = self.session.query(Entries).filter(Entries.slug == body.entry, Entries.group_id == self.group_id).first()
        if not entry:
            try:
                e = self.session.get(Entries, uuid.UUID(str(body.entry)))
                if e and e.group_id == self.group_id:
                    entry = e
            except (ValueError, TypeError):
                entry = None
        if not entry:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Entry '{body.entry}' not found.")
        # Revising is editing: an AUTHOR may revise only their own entries, and not approved/published ones.
        from marvin.routes._base.checks import require_can_edit_entry, require_playbook_rules

        require_can_edit_entry(self.user, self.group_id, entry)
        require_playbook_rules(self.session, self.user, self.group_id, entry.entry_type_id, entry.status)  # a published Playbook is an Admin's

        provider = self._configured_provider()
        model = (body.model_override or self._default_model()) if provider else None
        if not provider or not model:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="No AI provider is configured for this workspace.")

        self._check_budget()

        from marvin.services.ai.authoring import AuthoringService

        service = AuthoringService(
            self.session,
            self.group_id,
            self.user,
            provider,
            model,
            event_bus=self.event_bus,
            logger=self.logger,
        )
        try:
            result = service.revise(
                entry=entry,
                instruction=body.instruction,
                source=body.source,
                register=body.tone_register,
            )
        except HTTPException as he:
            if service.last_execution is not None:
                self._emit_ai_event(service.last_execution, "failed", str(he.detail))
            raise
        except Exception as e:
            if service.last_execution is not None:
                self._emit_ai_event(service.last_execution, "failed", str(e))
                self._maybe_emit_quota(service.last_execution, str(e))
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"Revise failed: {e}") from e

        execution = service.last_execution
        self.session.refresh(execution)
        self._emit_ai_event(execution, "completed", None)
        self._emit_budget_thresholds(execution)
        return result

    # ── Compose helpers ────────────────────────────────────────────────

    def _skeleton_data(self, schema_def, brief: str) -> dict:
        """Minimal valid data_json for a no-AI draft: required fields filled with type-appropriate
        placeholders, and the brief stashed into the first free-text field so it isn't lost."""
        from datetime import UTC, datetime

        def placeholder(f):
            t = f.type
            if t == "number":
                return 0
            if t == "boolean":
                return False
            if t == "select":
                opts = getattr(f, "options", []) or []
                if getattr(f, "multiple", False):
                    return opts[:1]
                return opts[0] if opts else ""
            if t == "date":
                return datetime.now(UTC).date().isoformat()
            if t == "datetime":
                return datetime.now(UTC).isoformat()
            if t == "json":
                return {}
            return ""  # text / textarea / markdown

        data: dict = {f.key: placeholder(f) for f in schema_def.get_required_fields()}
        for f in schema_def.fields:
            if f.type in ("markdown", "textarea", "text"):
                data[f.key] = brief
                break
        return data

    def _compose_skeleton(self, body, entry_type, schema_def, asset_attachments) -> dict:
        """No-AI fallback: create a blank draft of the type so /compose still works when AI is off."""
        brief = (body.brief or "").strip()
        first_line = brief.splitlines()[0].strip() if brief else ""
        title = first_line[:120] or f"New {entry_type.name}"
        entry = self.repos.entries.create(
            {
                "title": title,
                "entry_type_id": entry_type.id,
                "status": "inbox",
                "data_json": self._skeleton_data(schema_def, brief),
                "asset_attachments": asset_attachments or None,
                "created_by": self.user.id,
            }
        )
        self.session.commit()
        self._emit_entry_created(entry, entry_type)
        return {
            "entryId": str(entry.id),
            "status": entry.status,
            "title": title,
            "editUrl": entry_edit_url(entry.id),
            "reviewLink": entry_review_link(entry.id),
            "executionId": None,
            "totalTokens": None,
            "estimatedCostUsd": None,
            "generated": entry.data_json,
            "aiSkipped": True,
        }
