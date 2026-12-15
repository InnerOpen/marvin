"""Fixtures and helpers that several test modules share, first written for ``test_audit_settings``."""

from types import SimpleNamespace

from fastapi.testclient import TestClient
from pytest import fixture

from marvin.app import app
from marvin.core.dependencies import get_current_user
from marvin.db.models.users.roles import PlatformRole, WorkspaceRole
from marvin.services.events import audit_settings
from tests._workspaces import throwaway_workspace


@fixture
def workspace(db_session):
    from marvin.db.models.groups.preferences import GroupPreferencesModel

    with throwaway_workspace(db_session, "audit") as ws:
        if db_session.query(GroupPreferencesModel).filter_by(group_id=ws.gid).first() is None:
            db_session.add(GroupPreferencesModel(session=db_session, group_id=ws.gid))
            db_session.commit()
        audit_settings.invalidate()
        yield ws
        audit_settings.invalidate()


def _sign_in(workspace, role: WorkspaceRole | None, platform_role: PlatformRole = PlatformRole.NONE) -> TestClient:
    members = [SimpleNamespace(group_id=workspace.gid, workspace_role=role)] if role else []
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=workspace.uid,
        group_id=workspace.gid,
        active_group_id=workspace.gid,
        admin=False,
        is_superuser=False,
        full_name="AUDIT",
        email=f"{workspace.slug}@t.test",
        platform_role=platform_role,
        workspace_memberships=members,
        get_workspace_role=lambda group_id: role if str(group_id) == str(workspace.gid) else None,
    )
    return TestClient(app)
