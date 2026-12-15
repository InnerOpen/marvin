"""Writing an operation's output back."""

from fastapi import HTTPException


class WriteBack:
    """Put an operation's result back on the entity, when the caller may change it."""

    def _approval_mode(self) -> str:
        """Workspace approval_mode: suggest-only | allow-draft-update | allow-automatic-update."""
        from marvin.services.ai.approval import workspace_approval_mode

        return workspace_approval_mode(self.session, self.group_id)

    def _may_change(self, entity_type: str, obj) -> bool:
        """Whether the caller may edit this entry/asset/resource under the content roles (EDITOR+ any;
        an AUTHOR only their own unpublished entries; a published Playbook only an ADMIN)."""
        from marvin.db.models.users.roles import WorkspaceRole
        from marvin.routes._base.checks import require_can_edit_entry, require_playbook_rules, require_workspace_role

        try:
            if entity_type == "entry":
                require_can_edit_entry(self.user, self.group_id, obj)
                require_playbook_rules(self.session, self.user, self.group_id, obj.entry_type_id, obj.status)
            else:
                require_workspace_role(self.user, self.group_id, WorkspaceRole.EDITOR)
        except HTTPException:
            return False
        return True

    def _write_back(self, operation, entity_type, entity_id, output_json, execution_id) -> str | None:
        """Apply or stage an operation's output onto an entry/asset/resource, gated by approval_mode.

        Uses the operation's `writeback` field map. Returns "applied" | "staged" | "not_permitted"
        (the caller may not edit the entity) | "failed" | None (nothing to write back).
        Best-effort — never breaks the operation response.
        """
        if entity_type not in ("entry", "asset", "resource") or not entity_id or not isinstance(output_json, dict):
            return None
        writeback = getattr(operation, "writeback", None) or {}
        proposed = {target: output_json[out] for out, target in writeback.items() if out in output_json}
        if not proposed:
            return None

        from marvin.db.models.platform import Assets, Entries, Resources
        from marvin.repos.platform._suggestions import SuggestionWritebackMixin

        repo_map: dict[str, tuple[SuggestionWritebackMixin, type]] = {
            "entry": (self.repos.entries, Entries),
            "asset": (self.repos.assets, Assets),
            "resource": (self.repos.resources, Resources),
        }
        repo, model = repo_map[entity_type]
        obj = self.session.get(model, entity_id)
        if not obj or obj.group_id != self.group_id:
            return None
        if not self._may_change(entity_type, obj):
            # The output is still returned; it just isn't applied or staged onto something the caller
            # can't edit (an AUTHOR's operation on someone else's entry, or on any asset/resource).
            return "not_permitted"

        from marvin.services.ai.approval import may_apply

        should_apply = may_apply(self._approval_mode(), entity_type, getattr(obj, "status", None))

        try:
            if should_apply:
                repo.apply_fields(entity_id, proposed)
                if entity_type == "entry":
                    self._emit_entry_updated(obj)
                return "applied"
            repo.stage_suggestion(
                entity_id,
                {**proposed, "_meta": {"operation": operation.slug, "executionId": str(execution_id)}},
            )
            return "staged"
        except Exception as e:
            self.session.rollback()
            self.logger.warning(f"write-back failed for {entity_type} {entity_id}: {e}")
            return "failed"
