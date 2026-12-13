"""/api/platform/workspaces/{id}/members: a workspace's own member management (its Admin twin is tested separately)."""

import uuid

import pytest

from marvin.db.models.users.roles import WorkspaceRole
from marvin.db.models.users.users import Users
from marvin.db.models.users.workspace_members import WorkspaceMembers
from tests.signed_in import team  # noqa: F401 — fixture


@pytest.fixture
def newcomer(db_session, team):  # noqa: F811
    """A user of this workspace's who holds no membership yet."""
    uid = uuid.uuid4()
    db_session.execute(
        Users.__table__.insert().values(
            id=uid,
            group_id=team.gid,
            username=f"new-{uid.hex[:8]}",
            email=f"new-{uid.hex[:8]}@example.com",
            full_name="Newcomer",
            password="x",
            is_superuser=False,
            platform_role="NONE",
            auth_method="MARVIN",
        )
    )
    db_session.commit()
    yield uid
    db_session.query(WorkspaceMembers).filter(WorkspaceMembers.group_id == team.gid).delete(synchronize_session=False)
    db_session.commit()


def _url(team, user_id=None) -> str:  # noqa: F811
    base = f"/api/platform/workspaces/{team.gid}/members"
    return f"{base}/{user_id}" if user_id else base


def test_an_owner_can_add_read_change_and_remove_a_member(team, newcomer):  # noqa: F811
    owner = team.client(WorkspaceRole.OWNER)
    added = owner.post(_url(team), json={"userId": str(newcomer), "workspaceRole": "EDITOR"})
    assert added.status_code == 201, added.text

    assert [m["userId"] for m in owner.get(_url(team)).json()] == [str(newcomer)]
    assert owner.get(_url(team, newcomer)).json()["workspaceRole"] == "EDITOR"
    assert owner.post(_url(team), json={"userId": str(newcomer), "workspaceRole": "VIEWER"}).status_code == 409
    changed = owner.put(_url(team, newcomer), json={"workspaceRole": "VIEWER"})
    assert changed.status_code == 200 and changed.json()["workspaceRole"] == "VIEWER"
    assert owner.delete(_url(team, newcomer)).status_code == 200
    assert owner.get(_url(team, newcomer)).status_code == 404


def test_an_editor_can_neither_list_nor_change_members(db_session, team, newcomer):  # noqa: F811
    assert team.client(WorkspaceRole.OWNER).post(_url(team), json={"userId": str(newcomer), "workspaceRole": "VIEWER"}).status_code == 201
    editor = team.client(WorkspaceRole.EDITOR)

    codes = [
        editor.get(_url(team)).status_code,
        editor.post(_url(team), json={"userId": str(team.uid), "workspaceRole": "EDITOR"}).status_code,
        editor.put(_url(team, newcomer), json={"workspaceRole": "EDITOR"}).status_code,
        editor.delete(_url(team, newcomer)).status_code,
    ]

    assert codes == [403, 403, 403, 403]
    db_session.expire_all()
    [membership] = db_session.query(WorkspaceMembers).filter_by(group_id=team.gid).all()
    assert (membership.user_id, membership.workspace_role) == (newcomer, WorkspaceRole.VIEWER)
