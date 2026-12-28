"""A registration never creates a workspace (audit B3-07, Jared 2026-12-28).

`POST /api/users/register` with a `group` name used to make a workspace with preferences and the registrant as OWNER, but without the
setup Admin gives a new workspace (default types, the featured collection, the super admins' memberships): half a workspace, open to
anyone while ALLOW_SIGNUP is on, and the web form never asked for it. Workspaces are made by an administrator; a registration
joins the one an invitation token names.
"""

import uuid

import pytest
from fastapi.testclient import TestClient

from marvin.app import app
from marvin.core.config import get_app_settings
from marvin.db.models.groups import Groups
from marvin.db.models.groups.invite_tokens import GroupInviteToken
from marvin.db.models.users.roles import WorkspaceRole
from marvin.db.models.users.users import Users
from marvin.db.models.users.workspace_members import WorkspaceMembers
from marvin.repos.all_repositories import get_repositories
from marvin.schemas.group.invite_token import InviteTokenSave
from marvin.services.group.group_purge import purge_group_dependents


@pytest.fixture
def invitation(db_session):
    gid = uuid.uuid4()
    group = Groups(session=db_session, name=f"reg-{gid.hex[:8]}", slug=f"reg-{gid.hex[:8]}")
    group.id = gid
    db_session.add(group)
    db_session.commit()
    token = f"tok-{gid.hex[:10]}"
    get_repositories(db_session, group_id=None).group_invite_tokens.create(
        InviteTokenSave(uses_left=3, workspace_role=WorkspaceRole.EDITOR, group_id=gid, token=token)
    )
    yield type("Invitation", (), {"group_id": gid, "token": token, "tag": gid.hex[:8]})()
    db_session.rollback()
    db_session.query(WorkspaceMembers).filter(WorkspaceMembers.group_id == gid).delete(synchronize_session=False)
    db_session.query(GroupInviteToken).filter(GroupInviteToken.group_id == gid).delete(synchronize_session=False)
    db_session.query(Users).filter(Users.group_id == gid).delete(synchronize_session=False)
    purge_group_dependents(db_session, gid)
    db_session.query(Groups).filter(Groups.id == gid).delete(synchronize_session=False)
    db_session.commit()


@pytest.fixture
def signups_on(monkeypatch):
    monkeypatch.setattr(get_app_settings(), "ALLOW_SIGNUP", True)


def _body(tag, **extra):
    username = f"grace-{tag}-{uuid.uuid4().hex[:4]}"
    return {
        "email": f"{username}@t.test",
        "username": username,
        "fullName": "Grace Hopper",
        "password": "long-enough-pw",
        "passwordConfirm": "long-enough-pw",
        **extra,
    }


def _count(db_session, model, **where):
    db_session.expire_all()
    return db_session.query(model).filter_by(**where).count()


def test_a_workspace_name_without_an_invitation_is_refused_and_nothing_is_made(signups_on, db_session):
    name = f"Mine-{uuid.uuid4().hex[:8]}"
    body = _body(name[-8:], group=name)

    res = TestClient(app).post("/api/users/register", json=body)

    assert res.status_code == 400, res.text
    assert "invitation" in res.text and "administrator" in res.text
    assert _count(db_session, Groups, name=name) == 0, "no workspace was made"
    assert _count(db_session, Users, username=body["username"]) == 0, "no user was made"


def test_a_visit_with_neither_a_token_nor_a_name_fails_validation(signups_on, db_session):
    body = _body("none")

    res = TestClient(app).post("/api/users/register", json=body)

    assert res.status_code == 422 and "group_token" in res.text
    assert _count(db_session, Users, username=body["username"]) == 0


def test_with_signups_off_a_visit_without_a_token_is_still_refused_as_disabled(monkeypatch, db_session):
    monkeypatch.setattr(get_app_settings(), "ALLOW_SIGNUP", False)

    res = TestClient(app).post("/api/users/register", json=_body("off", group="Mine"))

    assert res.status_code == 403, res.text


def test_an_invitation_joins_its_workspace_with_its_role(signups_on, db_session, invitation):
    body = _body(invitation.tag, groupToken=invitation.token)

    res = TestClient(app).post("/api/users/register", json=body)

    assert res.status_code == 201, res.text
    user_id = uuid.UUID(res.json()["id"])
    db_session.expire_all()
    [membership] = db_session.query(WorkspaceMembers).filter_by(user_id=user_id).all()
    assert membership.group_id == invitation.group_id and membership.workspace_role == WorkspaceRole.EDITOR
    user = db_session.query(Users).filter_by(id=user_id).one()
    assert not any(getattr(user, flag, False) for flag in ("can_invite", "can_manage", "can_organize")), "no flags: the role is the invitation's"


def test_a_workspace_name_beside_an_invitation_is_ignored_and_the_old_fields_are_still_accepted(signups_on, db_session, invitation):
    name = f"Ignored-{invitation.tag}"
    body = _body(invitation.tag, groupToken=invitation.token, group=name, private=True, seedData=True, advanced=False)

    res = TestClient(app).post("/api/users/register", json=body)

    assert res.status_code == 201, res.text
    assert _count(db_session, Groups, name=name) == 0, "the invitation's workspace is the only one"
    db_session.expire_all()
    member = db_session.query(WorkspaceMembers).filter_by(user_id=uuid.UUID(res.json()["id"])).one()
    assert member.group_id == invitation.group_id


def test_the_service_no_longer_has_a_way_to_make_a_workspace():
    from marvin.services.user import registration_service

    assert not hasattr(registration_service.RegistrationService, "_register_new_group")
    assert not hasattr(registration_service, "create_group")
