"""The checks a run or a route makes before doing anything."""

from fastapi import HTTPException, status

from marvin.db.models.users.roles import WORKSPACE_ROLE_HIERARCHY, PlatformRole


class RunAccess:
    """Who is calling, from where, and whether the workspace has budget left."""

    def _require_role(self, min_role: int, detail: str) -> None:
        if self._user_role() < min_role:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)

    def _user_role(self) -> int:
        """The calling user's numeric workspace role for this group (platform admins → OWNER)."""
        from marvin.services.ai.operations.base import ROLE_OWNER

        if self.user.platform_role == PlatformRole.SUPER_ADMIN:
            return ROLE_OWNER
        for m in self.user.workspace_memberships:
            if m.group_id == self.group_id:
                return WORKSPACE_ROLE_HIERARCHY.get(m.workspace_role, 0)
        return 0

    def _check_invocation_source(self, source: str, operation_sources) -> str:
        """Gate a call by its invocation surface; returns the source it runs under (tool_gateway.check_invocation_source)."""
        from marvin.services.ai.tool_gateway import check_invocation_source

        return check_invocation_source(self.session, self.group_id, source, operation_sources)

    def _check_budget(self) -> None:
        from marvin.services.ai.budget import blocked_reason

        reason = blocked_reason(self.session, self.group_id)
        if reason:
            raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=reason)
