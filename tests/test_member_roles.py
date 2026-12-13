"""Workspace member roles: invitations, the invite permission, and a platform admin's user edit.

Regressions from 2026-10-01: a user invited as ADMIN joined as EDITOR (the form never sent the
role), inviting was gated on the legacy per-user `can_invite` flag instead of the workspace role,
and saving the admin's Edit user form always failed because the update schema demanded a password.
"""

import logging
import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pytest import fixture

from marvin.app import app
from marvin.core.dependencies import get_current_user
from marvin.db.models.users.roles import PlatformRole, WorkspaceRole, workspace_role_has_higher_or_equal_privilege
from marvin.repos.all_repositories import get_repositories
from marvin.routes._base.checks import OperationChecks
from marvin.schemas.user import UserAdminUpdate

GROUP_ID = uuid.uuid4()


def _checks(platform_role=PlatformRole.NONE, workspace_role=None) -> OperationChecks:
    """OperationChecks over a user stub: only the two attributes the role check reads."""
    user = SimpleNamespace(
        platform_role=platform_role,
        get_workspace_role=lambda group_id: workspace_role if group_id == GROUP_ID else None,
    )
    return OperationChecks(user)  # type: ignore[arg-type]


@pytest.mark.parametrize("role", [WorkspaceRole.OWNER, WorkspaceRole.ADMIN])
def test_can_manage_members_with_owner_or_admin_role_allows(role):
    assert _checks(workspace_role=role).can_manage_members(GROUP_ID)


@pytest.mark.parametrize("role", [WorkspaceRole.EDITOR, WorkspaceRole.AUTHOR, WorkspaceRole.VIEWER, None])
def test_can_manage_members_below_admin_or_non_member_is_forbidden(role):
    with pytest.raises(HTTPException) as exc:
        _checks(workspace_role=role).can_manage_members(GROUP_ID)
    assert exc.value.status_code == 403


def test_can_manage_members_admin_granting_owner_is_forbidden():
    with pytest.raises(HTTPException) as exc:
        _checks(workspace_role=WorkspaceRole.ADMIN).can_manage_members(GROUP_ID, granting=WorkspaceRole.OWNER)
    assert exc.value.status_code == 403


def test_can_manage_members_super_admin_outside_workspace_allows():
    checks = _checks(platform_role=PlatformRole.SUPER_ADMIN)
    assert checks.can_manage_members(GROUP_ID, granting=WorkspaceRole.OWNER)


def test_user_admin_update_ignores_password_and_unsent_fields():
    data = UserAdminUpdate.model_validate({"fullName": "Grace", "password": "plaintext"})
    assert data.model_dump(exclude_unset=True) == {"full_name": "Grace"}


@fixture
def workspace(db_session):
    """A throwaway workspace plus one existing user (can_invite on, so a reset would show)."""
    from marvin.db.models.groups import Groups
    from marvin.db.models.users.users import Users

    gid = uuid.uuid4()
    marker = gid.hex[:8]
    group = Groups(session=db_session, name=f"roles-{marker}", slug=f"roles-{marker}")
    group.id = gid
    db_session.add(group)
    db_session.flush()
    uid = uuid.uuid4()
    db_session.execute(
        Users.__table__.insert().values(
            id=uid,
            group_id=gid,
            username=f"u-{marker}",
            email=f"u-{marker}@t.test",
            full_name="Before",
            password="not-a-real-hash",
            is_superuser=False,
            platform_role="NONE",
            auth_method="MARVIN",
            can_invite=True,
        )
    )
    db_session.commit()
    yield SimpleNamespace(id=gid, name=group.name, marker=marker, user_id=uid)

    from marvin.db.models.groups.invite_tokens import GroupInviteToken
    from marvin.db.models.users.workspace_members import WorkspaceMembers

    db_session.rollback()
    db_session.query(WorkspaceMembers).filter(WorkspaceMembers.group_id == gid).delete()
    db_session.query(GroupInviteToken).filter(GroupInviteToken.group_id == gid).delete()
    db_session.query(Users).filter(Users.group_id == gid).delete()
    db_session.query(Groups).filter(Groups.id == gid).delete()
    db_session.commit()


def test_partial_admin_update_changes_only_sent_fields(db_session, workspace):
    repos = get_repositories(db_session, group_id=None)

    updated = repos.users.update(workspace.user_id, UserAdminUpdate(full_name="After"))

    assert updated.full_name == "After"
    assert updated.can_invite is True


def test_invitation_role_is_applied_on_registration(db_session, workspace):
    from marvin.db.models.users.workspace_members import WorkspaceMembers
    from marvin.schemas.group.invite_token import InviteTokenSave
    from marvin.schemas.user.registration import UserRegistrationCreate
    from marvin.services.user.registration_service import RegistrationService

    repos = get_repositories(db_session, group_id=None)
    token = f"tok-{workspace.marker}"
    repos.group_invite_tokens.create(InviteTokenSave(uses_left=1, workspace_role=WorkspaceRole.ADMIN, group_id=workspace.id, token=token))

    user = RegistrationService(logging.getLogger("test"), repos).register_user(
        UserRegistrationCreate(
            group_token=token,
            email=f"grace-{workspace.marker}@t.test",
            username=f"grace-{workspace.marker}",
            full_name="Grace",
            password="long-enough-pw",
            password_confirm="long-enough-pw",
        )
    )

    membership = db_session.query(WorkspaceMembers).filter_by(user_id=user.id, group_id=workspace.id).one()
    assert membership.workspace_role == WorkspaceRole.ADMIN


# ── Member management follows the same rank rule as invitations ──────────────


@fixture
def team(db_session):
    """A workspace with two OWNERs, two ADMINs, an EDITOR and a user who is not yet a member."""
    from marvin.db.models.groups import Groups
    from marvin.db.models.users.users import Users
    from marvin.db.models.users.workspace_members import WorkspaceMembers
    from marvin.services.group.group_purge import purge_group_dependents

    gid = uuid.uuid4()
    marker = gid.hex[:8]
    group = Groups(session=db_session, name=f"team-{marker}", slug=f"team-{marker}")
    group.id = gid
    db_session.add(group)
    db_session.flush()
    roles = {
        "owner": WorkspaceRole.OWNER,
        "owner2": WorkspaceRole.OWNER,
        "admin": WorkspaceRole.ADMIN,
        "admin2": WorkspaceRole.ADMIN,
        "editor": WorkspaceRole.EDITOR,
        "outsider": None,
    }
    ids = {name: uuid.uuid4() for name in roles}
    for name, user_id in ids.items():
        db_session.execute(
            Users.__table__.insert().values(
                id=user_id, group_id=gid, username=f"{name}-{marker}", email=f"{name}-{marker}@t.test", full_name=name, password="x",
                is_superuser=False, platform_role="NONE", auth_method="MARVIN",
            )
        )  # fmt: skip
        if roles[name]:
            db_session.add(WorkspaceMembers(session=db_session, user_id=user_id, group_id=gid, workspace_role=roles[name]))
    db_session.commit()

    def role_of(name: str):
        db_session.expire_all()
        row = db_session.query(WorkspaceMembers).filter_by(user_id=ids[name], group_id=gid).one_or_none()
        return row.workspace_role if row else None

    def sign_in(name: str, platform_role=PlatformRole.NONE) -> TestClient:
        role = roles[name]
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
            id=ids[name], group_id=gid, active_group_id=gid, admin=False, is_superuser=False, full_name=name, username=name,
            platform_role=platform_role,
            get_workspace_role=lambda group_id: role if str(group_id) == str(gid) else None,
            has_workspace_role=lambda group_id, required: (
                str(group_id) == str(gid) and role is not None and workspace_role_has_higher_or_equal_privilege(role, required)
            ),
        )  # fmt: skip
        return TestClient(app)

    yield SimpleNamespace(gid=gid, ids=ids, role_of=role_of, sign_in=sign_in, url=f"/api/platform/workspaces/{gid}/members")

    app.dependency_overrides.pop(get_current_user, None)
    db_session.rollback()
    purge_group_dependents(db_session, gid)
    db_session.query(WorkspaceMembers).filter(WorkspaceMembers.group_id == gid).delete()
    db_session.query(Users).filter(Users.group_id == gid).delete()
    db_session.query(Groups).filter(Groups.id == gid).delete()
    db_session.commit()


@pytest.mark.parametrize(
    "method, target, body",
    [
        ("PUT", "owner", {"workspaceRole": "ADMIN"}),
        ("DELETE", "owner", None),
        ("PUT", "editor", {"workspaceRole": "OWNER"}),
        ("PUT", "admin2", {"workspaceRole": "OWNER"}),
        ("POST", "outsider", {"workspaceRole": "OWNER"}),
    ],
)
def test_an_admin_cannot_demote_remove_or_make_an_owner(team, method, target, body):
    client = team.sign_in("admin")
    before = team.role_of(target)
    if method == "POST":
        res = client.post(team.url, json={"userId": str(team.ids[target]), **body})
    else:
        res = client.request(method, f"{team.url}/{team.ids[target]}", json=body)

    assert res.status_code == 403, res.text
    assert team.role_of(target) == before


def test_an_admin_still_manages_admins_and_below(team):
    client = team.sign_in("admin")

    assert client.put(f"{team.url}/{team.ids['editor']}", json={"workspaceRole": "ADMIN"}).status_code == 200
    assert client.put(f"{team.url}/{team.ids['admin2']}", json={"workspaceRole": "VIEWER"}).status_code == 200
    assert client.delete(f"{team.url}/{team.ids['admin2']}").status_code == 200
    assert client.post(team.url, json={"userId": str(team.ids["outsider"]), "workspaceRole": "ADMIN"}).status_code == 201
    assert (team.role_of("editor"), team.role_of("admin2"), team.role_of("outsider")) == (WorkspaceRole.ADMIN, None, WorkspaceRole.ADMIN)


@pytest.mark.parametrize("caller, platform_role", [("owner", PlatformRole.NONE), ("outsider", PlatformRole.SUPER_ADMIN)])
def test_an_owner_or_a_super_admin_still_manages_owners(team, caller, platform_role):
    client = team.sign_in(caller, platform_role)

    assert client.put(f"{team.url}/{team.ids['editor']}", json={"workspaceRole": "OWNER"}).status_code == 200
    assert client.put(f"{team.url}/{team.ids['owner2']}", json={"workspaceRole": "ADMIN"}).status_code == 200
    assert client.delete(f"{team.url}/{team.ids['editor']}").status_code == 200
    assert (team.role_of("owner2"), team.role_of("editor")) == (WorkspaceRole.ADMIN, None)


def test_the_last_owner_stays_even_for_a_super_admin(team):
    client = team.sign_in("outsider", PlatformRole.SUPER_ADMIN)
    assert client.delete(f"{team.url}/{team.ids['owner2']}").status_code == 200

    assert client.delete(f"{team.url}/{team.ids['owner']}").status_code == 403
    assert client.put(f"{team.url}/{team.ids['owner']}", json={"workspaceRole": "ADMIN"}).status_code == 403
    assert team.role_of("owner") == WorkspaceRole.OWNER


@pytest.mark.parametrize("caller, seen", [("admin", {"ADMIN", "EDITOR"}), ("owner", {"OWNER", "ADMIN", "EDITOR"})])
def test_the_invitation_list_shows_no_token_above_the_callers_role(team, db_session, caller, seen):
    """A listed token is usable by whoever reads it, so an ADMIN must not be shown an OWNER one."""
    from marvin.db.models.groups.invite_tokens import GroupInviteToken
    from marvin.schemas.group.invite_token import InviteTokenSave

    invites = get_repositories(db_session, group_id=team.gid).group_invite_tokens
    for role in (WorkspaceRole.OWNER, WorkspaceRole.ADMIN, WorkspaceRole.EDITOR):
        invites.create(InviteTokenSave(token=uuid.uuid4().hex, uses_left=1, workspace_role=role, group_id=team.gid))
    try:
        res = team.sign_in(caller).get("/api/groups/invitations")

        assert res.status_code == 200, res.text
        assert {item["workspaceRole"] for item in res.json()["items"]} == seen
    finally:
        db_session.rollback()
        db_session.query(GroupInviteToken).filter(GroupInviteToken.group_id == team.gid).delete()
        db_session.commit()
