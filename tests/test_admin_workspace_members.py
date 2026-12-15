"""The workspace-members APIs (admin and platform URL sets): removing a member and changing their role.

Regression from 2026-10-07: both read ``membership.username``, which the membership doesn't have (it carries
the user), so removing a member always answered 500 before removing anything, and a role change answered
500 after saving it. The admin workspace page's Remove button now uses this route.
"""

import uuid
from types import SimpleNamespace

from fastapi.testclient import TestClient
from pytest import fixture

from marvin.app import app
from marvin.core.dependencies import get_current_user
from marvin.db.models.users.roles import PlatformRole

URL_SETS = [("/api/admin", "workspace_management_admin"), ("/api/platform", "workspace_management")]


@fixture(params=URL_SETS, ids=["admin", "platform"])
def world(db_session, request):
    """A workspace and a user who is a VIEWER in it; a platform super admin calls, over each URL set in turn."""
    from marvin.db.models.groups import Groups
    from marvin.db.models.users.users import Users

    gid, uid, admin_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    marker = gid.hex[:8]
    group = Groups(session=db_session, name=f"awm-{marker}", slug=f"awm-{marker}")
    group.id = gid
    db_session.add(group)
    db_session.flush()
    for user_id, name, platform_role in ((uid, "awm", "NONE"), (admin_id, "awm-admin", "SUPER_ADMIN")):
        db_session.execute(
            Users.__table__.insert().values(
                id=user_id,
                group_id=gid,
                username=f"{name}-{marker}",
                email=f"{name}-{marker}@t.test",
                full_name=name.upper(),
                password="x",
                is_superuser=platform_role == "SUPER_ADMIN",
                platform_role=platform_role,
                auth_method="MARVIN",
            )
        )
    db_session.commit()
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=admin_id,
        group_id=gid,
        active_group_id=gid,
        admin=True,
        is_superuser=True,
        username="platform-admin",
        full_name="Platform Admin",
        platform_role=PlatformRole.SUPER_ADMIN,
    )
    client = TestClient(app)
    prefix, events_source = request.param
    base = f"{prefix}/workspaces/{gid}/members"
    res = client.post(base, json={"userId": str(uid), "workspaceRole": "VIEWER"})
    assert res.status_code in (200, 201), res.text
    yield SimpleNamespace(client=client, gid=gid, uid=uid, base=base, events_source=events_source)
    app.dependency_overrides.pop(get_current_user, None)
    from marvin.services.group.group_purge import purge_group_dependents

    db_session.rollback()
    purge_group_dependents(db_session, gid)
    db_session.query(Users).filter(Users.id.in_([uid, admin_id])).delete()
    db_session.query(Groups).filter(Groups.id == gid).delete()
    db_session.commit()


def _member_ids(world) -> set[str]:
    res = world.client.get(world.base)
    assert res.status_code == 200, res.text
    return {m["userId"] for m in res.json()}


def test_admin_removes_a_member(world):
    assert str(world.uid) in _member_ids(world)

    res = world.client.delete(f"{world.base}/{world.uid}")

    assert res.status_code == 200, res.text
    assert str(world.uid) not in _member_ids(world)


def test_admin_changes_a_members_role(world):
    res = world.client.put(f"{world.base}/{world.uid}", json={"workspaceRole": "EDITOR"})

    assert res.status_code == 200, res.text
    assert world.client.get(f"{world.base}/{world.uid}").json()["workspaceRole"] == "EDITOR"


def test_each_change_is_announced_with_its_routes_source(world, monkeypatch):
    from marvin.services.event_bus_service.event_bus_service import EventBusService

    sent = []
    monkeypatch.setattr(EventBusService, "dispatch", lambda self, **kw: sent.append((kw["integration_id"], kw["event_type"].name, kw["message"])))

    world.client.put(f"{world.base}/{world.uid}", json={"workspaceRole": "EDITOR"})
    world.client.delete(f"{world.base}/{world.uid}")

    assert [(source, event) for source, event, _ in sent] == [
        (world.events_source, "member_role_changed"),
        (world.events_source, "member_removed"),
    ]
    assert sent[0][2].endswith("role changed from VIEWER to EDITOR")


def test_a_user_who_is_not_a_member_is_not_found(world):
    res = world.client.get(f"{world.base}/{uuid.uuid4()}")

    assert res.status_code == 404 and "is not a member of workspace" in res.json()["detail"]


def test_the_events_source_is_not_something_a_caller_can_set():
    from tests._routes import api_routes

    members = [r for r in api_routes(app) if "/members" in r.path]

    assert members
    assert not [r.path for r in members if "member_events_source" in [p.name for p in r.dependant.query_params]]
    assert "member_events_source" not in str(app.openapi())
