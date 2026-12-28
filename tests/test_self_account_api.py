"""A signed-in user's own account over HTTP: GET/PUT /api/self and PUT /api/self/password."""

import uuid
from types import SimpleNamespace

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from marvin.app import app
from marvin.core.dependencies import get_current_user
from marvin.core.security import hash_password
from marvin.db.db_setup import generate_session
from marvin.db.models.groups import Groups
from marvin.db.models.users.roles import WorkspaceRole
from marvin.db.models.users.users import Users
from marvin.db.models.users.workspace_members import WorkspaceMembers
from marvin.repos.all_repositories import get_repositories
from marvin.services.group.group_purge import purge_group_dependents

OLD = "old-password-123"
NEW = "new-password-456"


@pytest.fixture
def people(db_session):
    """A workspace with two password users; `me` is signed in (loaded fresh per request)."""
    tag = uuid.uuid4().hex[:8]
    group = Groups(session=db_session, name=f"self-{tag}", slug=f"self-{tag}")
    db_session.add(group)
    db_session.commit()
    made = {}
    for name in ("me", "other"):
        uid = uuid.uuid4()
        made[name] = SimpleNamespace(id=uid, username=f"{name}-{tag}", email=f"{name}-{tag}@example.com")
        db_session.execute(
            Users.__table__.insert().values(
                id=uid,
                group_id=group.id,
                username=made[name].username,
                email=made[name].email,
                full_name=name.title(),
                password=hash_password(OLD),
                is_superuser=False,
                admin=False,
                platform_role="NONE",
                auth_method="MARVIN",
            )
        )
        db_session.add(WorkspaceMembers(session=db_session, user_id=uid, group_id=group.id, workspace_role=WorkspaceRole.EDITOR))
    db_session.commit()
    me = made["me"]

    def current(session: Session = Depends(generate_session)):
        return get_repositories(session, group_id=None).users.get_one(me.id, "id", any_case=False)

    app.dependency_overrides[get_current_user] = current

    def row(user):
        db_session.expire_all()
        return db_session.query(Users).filter(Users.id == user.id).one()

    def leave_workspace():
        db_session.query(WorkspaceMembers).filter(WorkspaceMembers.user_id == me.id).delete(synchronize_session=False)
        db_session.commit()

    yield SimpleNamespace(me=me, other=made["other"], client=TestClient(app), row=row, leave_workspace=leave_workspace)

    app.dependency_overrides.pop(get_current_user, None)
    db_session.rollback()
    purge_group_dependents(db_session, group.id)
    db_session.query(WorkspaceMembers).filter(WorkspaceMembers.group_id == group.id).delete(synchronize_session=False)
    db_session.query(Users).filter(Users.id.in_([u.id for u in made.values()])).delete(synchronize_session=False)
    db_session.query(Groups).filter(Groups.id == group.id).delete(synchronize_session=False)
    db_session.commit()


def _sign_in_with(username: str, password: str) -> int:
    return TestClient(app).post("/api/auth/token", data={"username": username, "password": password}).status_code


def test_changing_the_password_replaces_the_one_that_signs_in(people):
    res = people.client.put("/api/self/password", json={"currentPassword": OLD, "newPassword": NEW})

    assert res.status_code == 200, res.text
    assert _sign_in_with(people.me.username, NEW) == 200
    assert _sign_in_with(people.me.username, OLD) == 401


def test_a_wrong_current_password_changes_nothing(people):
    before = people.row(people.me).password

    res = people.client.put("/api/self/password", json={"currentPassword": "not-it-at-all", "newPassword": NEW})

    assert res.status_code == 400, res.text
    assert people.row(people.me).password == before


def test_a_profile_update_changes_only_the_fields_sent(people):
    res = people.client.put("/api/self", json={"fullName": "Renamed Person"})

    assert res.status_code == 200, res.text
    row = people.row(people.me)
    assert (row.full_name, row.username, row.email) == ("Renamed Person", people.me.username, people.me.email)
    assert people.client.get("/api/self").json()["fullName"] == "Renamed Person"


def test_a_profile_update_cannot_grant_a_platform_role(people):
    people.client.put("/api/self", json={"fullName": "Me", "admin": True, "platformRole": "SUPER_ADMIN", "isSuperuser": True})

    row = people.row(people.me)
    assert not row.admin and not row.is_superuser
    assert str(getattr(row.platform_role, "value", row.platform_role)) == "NONE"


@pytest.mark.parametrize(
    "field, message", [("email", "Email address already registered."), ("username", "Username already exists.")], ids=["email", "username"]
)
def test_taking_another_users_identity_is_a_conflict_that_changes_nothing(people, field, message):
    res = people.client.put("/api/self", json={field: getattr(people.other, field), "fullName": "Impostor"})

    assert res.status_code == 409, res.text
    assert res.json()["detail"]["message"] == message
    row = people.row(people.me)
    assert (getattr(row, field), row.full_name) == (getattr(people.me, field), "Me")
    assert getattr(people.row(people.other), field) == getattr(people.other, field)


def test_saving_the_profile_with_your_own_username_and_email_is_accepted(people):
    body = {"username": people.me.username, "email": people.me.email, "fullName": "Same Me"}

    res = people.client.put("/api/self", json=body)

    assert res.status_code == 200, res.text
    assert people.row(people.me).full_name == "Same Me"


# A user can be in no workspace (Admin-created, OIDC or LDAP sign-up, a fresh install's super admin): the account is still theirs.
@pytest.mark.parametrize(
    "path, body",
    [("/api/self", {"fullName": "No Workspace"}), ("/api/self/password", {"currentPassword": OLD, "newPassword": NEW})],
    ids=["profile", "password"],
)
def test_a_user_with_no_workspace_can_still_update_their_account(people, path, body):
    people.leave_workspace()

    res = people.client.put(path, json=body)

    assert res.status_code == 200, res.text


@pytest.mark.parametrize("path, body", [("/api/self", {"fullName": "x"}), ("/api/self/password", {"newPassword": NEW})])
def test_an_anonymous_caller_is_refused(path, body):
    app.dependency_overrides.pop(get_current_user, None)
    assert TestClient(app).put(path, json=body).status_code == 401


# Personal API tokens belong to the person, not a workspace: every route works for a user who is in none (a fresh install's
# super admin before the first workspace, a sign-up through OIDC or LDAP).
def test_a_user_with_no_workspace_can_manage_their_api_tokens(people):
    people.leave_workspace()
    tokens = "/api/self/api-tokens"

    made = people.client.post(tokens, json={"name": "no workspace"})
    assert made.status_code == 201, made.text
    token_id = made.json()["id"]

    assert [t["id"] for t in people.client.get(tokens).json()] == [token_id]
    assert people.client.get(f"{tokens}/{token_id}").status_code == 200
    assert people.client.patch(f"{tokens}/{token_id}", json={"description": "still mine"}).status_code == 200
    assert people.client.post(f"{tokens}/{token_id}/rotate").status_code == 200
    assert people.client.post(f"{tokens}/{token_id}/revoke").status_code == 200
    assert people.client.delete(f"{tokens}/{token_id}").status_code == 200
