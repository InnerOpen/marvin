"""Fixtures and helpers that several test modules share, first written for ``test_content_role_gates``."""

from types import SimpleNamespace

from fastapi.testclient import TestClient
from pytest import fixture

from marvin.app import app
from marvin.core.dependencies import get_current_user
from marvin.db.models.users.roles import PlatformRole, WorkspaceRole
from tests._workspaces import throwaway_workspace

P = "/api/platform"

V, A, E, AD = WorkspaceRole.VIEWER, WorkspaceRole.AUTHOR, WorkspaceRole.EDITOR, WorkspaceRole.ADMIN


@fixture
def workspace(db_session):
    """A workspace with two users in it (`uid` signs in; `other` owns entries the caller didn't write)."""
    from marvin.db.models.platform.assets import Assets
    from marvin.db.models.platform.resources import Resources

    # Not purged by group, and they hold NOT NULL user references.
    with throwaway_workspace(db_session, "cgate", others=1, not_purged=(Assets, Resources)) as ws:
        ws.other = ws.others[0]
        yield ws


def _sign_in(workspace, role: WorkspaceRole | None, platform_role: PlatformRole = PlatformRole.NONE, user_id=None) -> TestClient:
    """Make a workspace user the caller, holding `role` in it (None = not a member)."""
    members = [SimpleNamespace(group_id=workspace.gid, workspace_role=role)] if role else []
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=user_id or workspace.uid,
        group_id=workspace.gid,
        active_group_id=workspace.gid,
        admin=False,
        is_superuser=False,
        full_name="GATE",
        email=f"{workspace.slug}@t.test",
        platform_role=platform_role,
        workspace_memberships=members,
        get_workspace_role=lambda group_id: role if str(group_id) == str(workspace.gid) else None,
    )
    return TestClient(app)
