"""A personal API token can be pinned to one workspace when it is created (or left global, as before).

A pinned token is its owner as seen from that workspace alone: it reaches only that workspace whatever the person's active
workspace is, has no platform-admin reach, and cannot manage tokens or the account, so it cannot mint a wider one.

A pinned token can also carry a role cap: the most it may act as in its workspace. It lowers what its owner has there and never raises it.
"""

import uuid
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy import select

from marvin.app import app
from marvin.db.models.groups import Groups
from marvin.db.models.platform.event_log import EventLogModel
from marvin.db.models.users.users import LongLiveToken, Users
from marvin.db.models.users.workspace_members import WorkspaceMembers
from tests._no_workspace import _client, _group, _join, _user


@pytest.fixture
def pins(db_session):
    """A person in two workspaces (active in beta), a super admin in alpha, and a workspace the person is not in."""
    marker = uuid.uuid4().hex[:8]
    alpha, beta, outside = (_group(db_session, f"{n}-{marker}") for n in ("Alpha", "Beta", "Outside"))
    person = _user(db_session, f"{marker}-p", home=alpha.id, active=beta.id)
    _join(db_session, person, alpha, "OWNER")
    _join(db_session, person, beta, "OWNER")
    admin = _user(db_session, f"{marker}-a", super_admin=True, home=alpha.id)
    _join(db_session, admin, alpha, "OWNER")
    db_session.commit()
    yield SimpleNamespace(alpha=alpha, beta=beta, outside=outside, person=person, admin=admin, me=_client(person), boss=_client(admin))
    from marvin.services.group.group_purge import purge_group_dependents

    db_session.rollback()
    ids = db_session.execute(select(Users.id).where(Users.username.like(f"nw-{marker}%"))).scalars().all()
    db_session.execute(sa.delete(EventLogModel).where(EventLogModel.user_id.in_(ids)))
    db_session.execute(sa.delete(LongLiveToken).where(LongLiveToken.user_id.in_(ids)))
    db_session.execute(sa.delete(WorkspaceMembers).where(WorkspaceMembers.user_id.in_(ids)))
    db_session.execute(sa.delete(Users).where(Users.id.in_(ids)))
    for group in (alpha, beta, outside):
        purge_group_dependents(db_session, group.id)
        db_session.delete(db_session.get(Groups, group.id))
    db_session.commit()


def _mint(client: TestClient, **body) -> dict:
    res = client.post("/api/self/api-tokens", json={"name": "t", **body})
    assert res.status_code in (200, 201), res.text
    return res.json()


def _as(token: dict) -> TestClient:
    return TestClient(app, headers={"Authorization": f"Bearer {token['token']}"})


def test_a_token_made_without_a_workspace_is_global_and_follows_the_active_workspace(pins):
    token = _mint(pins.me)
    assert token.get("groupId") is None
    current = _as(token).get("/api/self/workspaces/current").json()
    assert current["id"] == str(pins.beta.id)  # the person's active workspace, as before


def test_a_pinned_token_reaches_only_its_workspace_even_when_another_is_active(pins):
    token = _mint(pins.me, groupId=str(pins.alpha.id))
    assert token["groupId"] == str(pins.alpha.id)
    api = _as(token)
    assert api.get("/api/self/workspaces/current").json()["id"] == str(pins.alpha.id)  # not beta, the person's active one
    listed = api.get("/api/self/workspaces").json()
    assert [w["workspace"]["id"] for w in listed] == [str(pins.alpha.id)]
    assert api.get("/api/platform/entries").status_code == 200


def test_a_token_cannot_be_pinned_to_a_workspace_the_person_is_not_in(pins):
    res = pins.me.post("/api/self/api-tokens", json={"name": "t", "groupId": str(pins.outside.id)})
    assert res.status_code in (403, 404), res.text
    assert pins.me.post("/api/self/api-tokens", json={"name": "t", "groupId": str(uuid.uuid4())}).status_code in (403, 404)


def test_a_pinned_token_has_no_platform_admin_reach_but_the_same_admins_global_token_does(pins):
    pinned, global_ = _mint(pins.boss, groupId=str(pins.alpha.id)), _mint(pins.boss)
    assert _as(global_).get("/api/admin/about").status_code == 200
    assert _as(pinned).get("/api/admin/about").status_code in (401, 403)


def test_a_pinned_token_cannot_mint_manage_or_switch(pins):
    api = _as(_mint(pins.me, groupId=str(pins.alpha.id)))
    assert api.post("/api/self/api-tokens", json={"name": "wider"}).status_code == 403  # no escaping the pin
    assert api.get("/api/self/api-tokens").status_code == 403
    switch = api.put("/api/self/workspaces/current", json={"workspace": str(pins.beta.id)})  # the person is in beta, so only the pin refuses
    assert switch.status_code == 403, switch.text
    assert api.get("/api/self/workspaces/current").json()["id"] == str(pins.alpha.id)


def test_a_pinned_token_stops_working_when_its_owner_leaves_the_workspace(pins, db_session):
    api = _as(_mint(pins.me, groupId=str(pins.alpha.id)))
    assert api.get("/api/platform/entries").status_code == 200
    db_session.execute(sa.delete(WorkspaceMembers).where(WorkspaceMembers.user_id == pins.person.id, WorkspaceMembers.group_id == pins.alpha.id))
    db_session.commit()
    assert api.get("/api/platform/entries").status_code == 403  # refused for the workspace, not as bad credentials


def test_the_token_list_says_which_workspace_each_is_pinned_to(pins):
    _mint(pins.me, groupId=str(pins.alpha.id))
    _mint(pins.me)
    rows = pins.me.get("/api/self/api-tokens").json()
    assert sorted(str(r.get("groupId")) for r in rows) == sorted([str(pins.alpha.id), "None"])


def test_deleting_the_workspace_deletes_its_pinned_tokens_rather_than_widening_them(db_session):
    column = LongLiveToken.__table__.c.group_id
    assert [fk.ondelete for fk in column.foreign_keys] == ["CASCADE"] and column.nullable is True


def test_the_long_lived_jwt_form_of_a_pinned_token_is_scoped_too(pins, db_session):
    from marvin.core.dependencies.dependencies import validate_long_live_token

    token = _mint(pins.me, groupId=str(pins.alpha.id))
    view = validate_long_live_token(db_session, token["token"], str(pins.person.id))
    assert view.token_workspace_id == pins.alpha.id and [m.group_id for m in view.workspace_memberships] == [pins.alpha.id]
    assert view.active_group_id == pins.alpha.id


def test_a_pinned_token_cannot_create_a_workspace(pins):
    api = _as(_mint(pins.boss, groupId=str(pins.alpha.id)))
    res = api.post("/api/admin/groups", json={"name": "Elsewhere"})
    assert res.status_code == 403, res.text


def test_refresh_with_an_api_token_is_refused_so_it_cannot_become_a_session(pins):
    for token in (_mint(pins.me, groupId=str(pins.alpha.id)), _mint(pins.me)):
        assert _as(token).get("/api/auth/refresh").status_code == 403


def test_refresh_with_a_signed_in_session_returns_a_new_one(pins):
    res = pins.me.get("/api/auth/refresh")

    assert res.status_code == 200, res.text
    assert res.json()["access_token"]


def test_a_pinned_token_cannot_disconnect_an_mcp_app(pins):
    api = _as(_mint(pins.me, groupId=str(pins.alpha.id)))

    assert api.post(f"/api/users/self/connected-apps/{uuid.uuid4()}/revoke").status_code == 403


# -- role cap ------------------------------------------------------------------------------------------------------------------------

EXPORT = "/api/platform/workspace/export"  # needs ADMIN in the workspace
RESOURCES = "/api/platform/resources"  # creating one needs EDITOR
A_RESOURCE = {"slug": "cap-probe", "name": "Cap probe", "resourceType": "tool"}


def _can_export(api: TestClient) -> bool:
    return api.get(EXPORT).status_code == 200


def _can_write(api: TestClient) -> bool:
    res = api.post(RESOURCES, json={**A_RESOURCE, "slug": f"cap-{uuid.uuid4().hex[:8]}"})
    assert res.status_code in (201, 403), res.text
    return res.status_code == 201


def test_a_role_cap_lowers_what_a_pinned_token_may_do(pins):
    uncapped = _as(_mint(pins.me, groupId=str(pins.alpha.id)))
    assert _can_export(uncapped) and _can_write(uncapped)  # the owner's own role: OWNER

    editor = _as(_mint(pins.me, groupId=str(pins.alpha.id), roleCap="EDITOR"))
    assert _can_write(editor)
    assert not _can_export(editor)  # export needs ADMIN, and the token acts as EDITOR at most

    viewer = _as(_mint(pins.me, groupId=str(pins.alpha.id), roleCap="VIEWER"))
    assert viewer.get("/api/platform/collections").status_code == 200  # reading still works
    assert not _can_write(viewer) and not _can_export(viewer)


def test_a_role_cap_never_raises_a_role(pins, db_session):
    _join(db_session, pins.person, pins.outside, "VIEWER")
    db_session.commit()
    api = _as(_mint(pins.me, groupId=str(pins.outside.id), roleCap="OWNER"))
    assert not _can_write(api) and not _can_export(api)  # still the viewer the person is there


def test_a_role_cap_needs_a_pin(pins):
    res = pins.me.post("/api/self/api-tokens", json={"name": "t", "roleCap": "EDITOR"})
    assert res.status_code == 422, res.text
    assert pins.me.post("/api/self/api-tokens", json={"name": "t", "groupId": str(pins.alpha.id), "roleCap": "BOSS"}).status_code == 422


def test_the_cap_is_reported_on_create_and_in_the_list(pins):
    made = _mint(pins.me, groupId=str(pins.alpha.id), roleCap="EDITOR")
    assert made["roleCap"] == "EDITOR"
    rows = {r["id"]: r for r in pins.me.get("/api/self/api-tokens").json()}
    assert rows[made["id"]]["roleCap"] == "EDITOR"
    assert _mint(pins.me)["roleCap"] is None  # no cap by default


def test_a_rotated_token_keeps_its_cap(pins):
    made = _mint(pins.me, groupId=str(pins.alpha.id), roleCap="EDITOR")
    rotated = pins.me.post(f"/api/self/api-tokens/{made['id']}/rotate")
    assert rotated.status_code == 200, rotated.text
    assert rotated.json()["token"] != made["token"]
    new = _as(rotated.json())
    assert _can_write(new) and not _can_export(new)


def test_the_long_lived_jwt_form_of_a_capped_token_is_capped_too(pins, db_session):
    from marvin.core.dependencies.dependencies import validate_long_live_token
    from marvin.db.models.users.roles import WorkspaceRole

    token = _mint(pins.me, groupId=str(pins.alpha.id), roleCap="AUTHOR")
    view = validate_long_live_token(db_session, token["token"], str(pins.person.id))
    assert [m.workspace_role for m in view.workspace_memberships] == [WorkspaceRole.AUTHOR]


def test_a_cap_that_is_not_a_role_closes_the_token_rather_than_opening_it(pins, db_session):
    from marvin.core.dependencies.dependencies import scoped_view
    from marvin.db.models.users.roles import WorkspaceRole

    view = scoped_view(pins.person, pins.alpha.id, "NOT-A-ROLE")
    assert [m.workspace_role for m in view.workspace_memberships] == [WorkspaceRole.VIEWER]


NOPE = "00000000-0000-4000-8000-000000000000"

# Routes the workspace's Admin or Owner alone may use, one for each gate idiom: members (including promoting someone), secrets (reading one
# out), integrations, variables, AI settings, the backup key and the workspace's preferences. None needs a real record: the gate answers first.
ADMIN_ONLY = [
    ("GET", "/api/platform/workspaces/{gid}/members", None),
    ("PUT", f"/api/platform/workspaces/{{gid}}/members/{NOPE}", {"workspaceRole": "OWNER"}),
    ("DELETE", f"/api/platform/workspaces/{{gid}}/members/{NOPE}", None),
    ("POST", f"/api/groups/secrets/{NOPE}/reveal", None),
    ("DELETE", f"/api/groups/secrets/{NOPE}", None),
    ("GET", "/api/groups/integrations/health", None),
    ("DELETE", f"/api/groups/variables/{NOPE}", None),
    ("DELETE", "/api/groups/ai-settings/bubble-lines", None),
    ("GET", "/api/platform/workspace/backup-key", None),
    ("PATCH", "/api/groups/{gid}/preferences", {}),
]


@pytest.mark.parametrize(("method", "path", "body"), ADMIN_ONLY, ids=[f"{m} {p.split('/api/')[1][:40]}" for m, p, _ in ADMIN_ONLY])
def test_an_editor_capped_token_is_refused_what_only_an_admin_may_do(pins, method, path, body):
    """The promise on the Add a worker page: a token capped at Editor cannot change members, settings or secrets, even for an Owner."""
    url = path.format(gid=pins.alpha.id)
    kwargs = {"json": body} if body is not None else {}
    owner = _as(_mint(pins.me, groupId=str(pins.alpha.id)))
    capped = _as(_mint(pins.me, groupId=str(pins.alpha.id), roleCap="EDITOR"))
    assert owner.request(method, url, **kwargs).status_code != 403, "the route's gate should let the workspace Owner's own token through"
    assert capped.request(method, url, **kwargs).status_code == 403


def test_an_editor_capped_token_still_does_editor_work(pins):
    capped = _as(_mint(pins.me, groupId=str(pins.alpha.id), roleCap="EDITOR"))
    assert capped.delete(f"/api/platform/resources/{NOPE}").status_code == 404  # past the gate: there is just no such resource


def test_the_lesser_of_a_role_and_a_cap():
    from marvin.db.models.users.roles import WorkspaceRole as R
    from marvin.db.models.users.roles import lower_workspace_role

    assert lower_workspace_role(R.OWNER, R.EDITOR) is R.EDITOR
    assert lower_workspace_role(R.VIEWER, R.OWNER) is R.VIEWER  # never raised
    assert lower_workspace_role(R.ADMIN, None) is R.ADMIN
    assert lower_workspace_role(R.EDITOR, R.EDITOR) is R.EDITOR
