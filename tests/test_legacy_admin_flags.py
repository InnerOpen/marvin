"""The old `admin` / `is_superuser` flags grant nothing: `platform_role` and workspace membership decide."""

import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from marvin.app import app
from marvin.core.dependencies import get_current_user
from marvin.db.models.groups import Groups
from marvin.db.models.users.roles import PlatformRole, WorkspaceRole
from marvin.db.models.users.users import Users
from marvin.db.models.users.workspace_members import WorkspaceMembers
from marvin.repos.all_repositories import get_repositories
from marvin.repos.seed import init_users
from marvin.services.ai.executions import user_sees_every_run
from marvin.services.ai.operations.base import ROLE_VIEWER
from marvin.services.ai.tools.base import user_role
from marvin.services.automation.authz import resolve_authorizer_role

NOPE = "00000000-0000-4000-8000-000000000000"


@pytest.fixture
def world(db_session):
    """Two workspaces and a maker of users: each lives in `home` as a viewer and is no member of `other`."""
    made: list[uuid.UUID] = []

    def workspace(label: str) -> uuid.UUID:
        gid = uuid.uuid4()
        group = Groups(session=db_session, name=f"{label}-{gid.hex[:8]}", slug=f"{label}-{gid.hex[:8]}")
        group.id = gid
        db_session.add(group)
        db_session.commit()
        return gid

    home, other = workspace("flags-home"), workspace("flags-other")

    def user(role: PlatformRole = PlatformRole.NONE, *, admin: bool, is_superuser: bool, member: bool = True) -> uuid.UUID:
        uid = uuid.uuid4()
        db_session.execute(
            Users.__table__.insert().values(
                id=uid, group_id=home, username=f"f-{uid.hex[:8]}", email=f"f-{uid.hex[:8]}@t.test", full_name="F", password="x",
                auth_method="MARVIN", platform_role=role, admin=admin, is_superuser=is_superuser,
            )
        )  # fmt: skip
        db_session.commit()
        if member:
            db_session.add(WorkspaceMembers(session=db_session, user_id=uid, group_id=home, workspace_role=WorkspaceRole.VIEWER))
            db_session.commit()
        made.append(uid)
        return uid

    def client(uid: uuid.UUID) -> TestClient:
        def current():
            found = get_repositories(db_session, group_id=None).users.get_one(uid)
            return found.model_copy(update={"active_group_id": home})

        app.dependency_overrides[get_current_user] = current
        return TestClient(app)

    yield SimpleNamespace(home=home, other=other, user=user, client=client)

    app.dependency_overrides.pop(get_current_user, None)
    from marvin.services.group.group_purge import purge_group_dependents

    db_session.rollback()
    db_session.query(WorkspaceMembers).filter(WorkspaceMembers.user_id.in_(made)).delete()
    db_session.query(Users).filter(Users.id.in_(made)).delete()
    for gid in (home, other):
        purge_group_dependents(db_session, gid)
        db_session.query(Groups).filter(Groups.id == gid).delete()
    db_session.commit()


#: (method, path, body): each needs the platform role or a workspace role the viewer of `home` does not have.
GATED = [
    ("GET", "/api/admin/users", None),
    ("PATCH", "/api/groups/{other}/preferences", {}),
    ("GET", "/api/groups/{other}/preferences", None),
    ("GET", "/api/platform/workspaces/{other}/email-templates", None),
    ("POST", f"/api/platform/workspaces/{{home}}/email-templates/{NOPE}/test", {"recipient_email": "a@example.com"}),
    ("DELETE", "/api/groups/ai-settings/bubble-lines", None),
    ("DELETE", f"/api/groups/variables/{NOPE}", None),
    ("DELETE", f"/api/platform/resources/{NOPE}", None),
    ("DELETE", "/api/ai/agents/no-such-agent", None),
]
IDS = [f"{m} {p}" for m, p, _ in GATED]


def _call(client: TestClient, world, method: str, path: str, body):
    url = path.format(home=world.home, other=world.other)
    return client.request(method, url, **({"json": body} if body is not None else {}))


@pytest.mark.parametrize(("method", "path", "body"), GATED, ids=IDS)
def test_the_legacy_flags_open_nothing(world, method, path, body):
    demoted = world.user(admin=True, is_superuser=True)

    response = _call(world.client(demoted), world, method, path, body)

    assert response.status_code == 403, response.text


@pytest.mark.parametrize(("method", "path", "body"), GATED, ids=IDS)
def test_a_super_admin_without_the_legacy_flags_passes_every_gate(world, method, path, body):
    boss = world.user(PlatformRole.SUPER_ADMIN, admin=False, is_superuser=False, member=False)

    response = _call(world.client(boss), world, method, path, body)

    assert response.status_code != 403 and response.status_code < 500, response.text


def test_a_demoted_super_admin_loses_platform_access(world):
    boss = world.user(PlatformRole.SUPER_ADMIN, admin=False, is_superuser=False)
    other_boss = world.user(PlatformRole.SUPER_ADMIN, admin=True, is_superuser=True)
    assert world.client(boss).put(f"/api/admin/users/{other_boss}", json={"platformRole": "NONE"}).status_code == 200

    response = world.client(other_boss).get("/api/admin/users")

    assert response.status_code == 403, response.text


def test_the_legacy_flags_give_no_role_outside_the_routes(db_session, world):
    uid = world.user(admin=True, is_superuser=True, member=False)
    user = get_repositories(db_session, group_id=None).users.get_one(uid)

    assert user_sees_every_run(user, world.other) is False
    assert user_role(user, world.other) == 0
    assert resolve_authorizer_role(db_session, world.other, uid) == 0
    assert ROLE_VIEWER > 0


def test_the_first_admin_of_a_fresh_install_is_a_super_admin(monkeypatch):
    """The gates read `platform_role` only, so the seeded admin must have it (the fresh-install journey signs in)."""
    created = []
    fake = SimpleNamespace(
        users=SimpleNamespace(create=lambda data: created.append(data) or SimpleNamespace(email=data["email"], platform_role=data["platform_role"]))
    )
    monkeypatch.setattr(init_users.settings, "IS_DEMO", False)

    init_users.default_user_init(fake)

    assert [u["platform_role"] for u in created] == [PlatformRole.SUPER_ADMIN]


def test_the_payload_of_admins_create_user_page_makes_a_super_admin(db_session, world):
    """frontend/src/pages/admin/users/new.astro posts its form fields as they are."""
    boss = world.user(PlatformRole.SUPER_ADMIN, admin=False, is_superuser=False)
    marker = uuid.uuid4().hex[:8]
    body = {"email": f"new-{marker}@t.test", "full_name": "New Boss", "password": "long-enough-1", "platform_role": "SUPER_ADMIN"}

    response = world.client(boss).post("/api/admin/users", json=body)

    assert response.status_code == 201, response.text
    created = uuid.UUID(response.json()["id"])
    try:
        assert response.json()["platformRole"] == "SUPER_ADMIN"
        assert world.client(created).get("/api/admin/users").status_code == 200
    finally:
        db_session.query(Users).filter(Users.id == created).delete()
        db_session.commit()
