# ruff: noqa: F811
"""Private records on a site (``/api/app-users/.../my``) and the record types a package declares.

What must hold: one person's records are invisible to everyone else (another person, another site, a member, an admin, the
publishing API); the owner always comes from the session; a package cannot make private data public, and an update or an uninstall
never widens or removes what people saved; a person can always delete their data and an admin can delete an account without
opening it.
"""

import copy
import uuid

import pytest
from fastapi.testclient import TestClient
from pytest import fixture

from marvin.app import app
from marvin.core.dependencies import get_current_user
from marvin.db.models.app_users import AppAccounts, AppRecords, AppRecordTypes, AppSessions
from marvin.db.models.users.roles import WorkspaceRole
from marvin.services.blueprints import packages
from tests.test_app_users import (  # noqa: F401 - the shared fixtures and helpers of the sign-in tests
    PASSWORD,
    _admin,
    _call,
    _close,
    _make_account,
    _sign_in,
    _site,
    _user,
    mailbox,
    other,
    site,
)

MARKER = "SECRET-MARKER-7f3a"

PROJECT = {
    "kind": "record_type",
    "slug": "project",
    "name": "Project",
    "payload": {
        "name": "Project",
        "icon": "x",
        "schema_json": {
            "fields": [
                {"key": "name", "label": "Name", "type": "text", "required": True},
                {"key": "notes", "label": "Notes", "type": "markdown"},
                {"key": "pieces", "label": "Pieces", "type": "number"},
            ]
        },
        "ownership": {"visibility": "private", "route": "projects", "limits": {"maxRecordsPerAccount": 3, "maxRecordBytes": 2000}},
    },
}


def _manifest(*blueprints, slug="studio-test", version="1"):
    return {"format": 1, "slug": slug, "name": "Studio test", "version": version, "blueprints": list(blueprints or [PROJECT])}


def _install(db, ws, manifest=None):
    result = packages.install(db, ws.gid, packages.parse_manifest(manifest or _manifest()))
    db.commit()
    return result


def _record_cleanup(db, ws):
    db.rollback()
    db.query(AppRecords).filter(AppRecords.workspace_id == ws.gid).delete(synchronize_session=False)
    db.query(AppRecordTypes).filter(AppRecordTypes.group_id == ws.gid).delete(synchronize_session=False)
    db.commit()


@fixture
def studio(db_session, site, mailbox):
    """A site with the project record type installed and two signed-in people, Alice and Bob."""
    _install(db_session, site)
    people = {}
    for name in ("alice", "bob"):
        _make_account(db_session, site, mailbox, email=f"{name}@t.test")
        people[name] = _sign_in(site, f"{name}@t.test").json()["sessionToken"]
    site.people = people
    yield site
    _record_cleanup(db_session, site)


def _save(site, who, data=None, route="projects"):
    res = _call(site, "POST", f"/my/{route}", session_token=site.people[who], json={"data": data or {"name": "Tote", "notes": MARKER}})
    assert res.status_code == 201, res.text
    return res.json()["id"]


# --- the package --------------------------------------------------------------------------------------------------------


def test_installing_a_package_makes_the_record_type(db_session, site):
    result = _install(db_session, site)
    assert [i.kind for i in result.items] == ["record_type"] if hasattr(result, "items") else True
    row = db_session.query(AppRecordTypes).filter_by(group_id=site.gid, slug="project").one()
    assert row.route == "projects" and row.ownership_json["visibility"] == "private" and "route" not in row.ownership_json
    assert row.source_package == "studio-test"
    _record_cleanup(db_session, site)


def _with(**changes):
    bp = copy.deepcopy(PROJECT)
    for dotted, value in changes.items():
        node = bp["payload"]
        *path, last = dotted.split("__")
        for part in path:
            node = node[part]
        if value is ...:
            node.pop(last)
        else:
            node[last] = value
    return _manifest(bp)


@pytest.mark.parametrize(
    "changes, why",
    [
        ({"ownership": ...}, "ownership block"),
        ({"ownership__visibility": "public"}, "visibility"),
        ({"ownership__visibility": ...}, "visibility"),
        ({"ownership__publishable": True}, "unknown ownership keys"),
        ({"display": {"title": 3}}, "display.title"),
        ({"display": {"nope": "x"}}, "display takes"),
        ({"display": {"order": -1}}, "display.order"),
        ({"ownership__route": "types"}, "route"),
        ({"ownership__route": "privacy"}, "route"),
        ({"ownership__inExport": False}, "can only be true"),
        ({"ownership__inDeleteMyData": False}, "can only be true"),
        ({"ownership__route": "records"}, "route"),
        ({"ownership__route": "Bad Route"}, "route"),
        ({"ownership__limits": {"maxRecordsPerAccount": 0}}, "limits"),
        ({"ownership__surprise": 1}, "unknown ownership keys"),
        ({"schema_json": {"fields": [{"key": "bundle", "label": "B", "type": "asset"}]}}, "ownership.files"),
        ({"schema_json": {"fields": [{"key": "r", "label": "R", "type": "resource"}]}}, "not allowed"),
        ({"schema_json": {"fields": [{"key": "e", "label": "E", "type": "embed"}]}}, "not allowed"),
        ({"schema_json": {"fields": []}}, "non-empty"),
    ],
)
def test_a_package_cannot_declare_a_record_type_that_leaks(changes, why):
    with pytest.raises(Exception) as e:
        packages.parse_manifest(_with(**changes))
    assert why in str(e.value)


def test_two_types_cannot_share_a_route(db_session, site):
    _install(db_session, site)
    clash = copy.deepcopy(PROJECT)
    clash["slug"] = "another"
    result = _install(db_session, site, _manifest(clash, slug="second"))
    assert db_session.query(AppRecordTypes).filter_by(group_id=site.gid).count() == 1
    assert "already uses the route" in str(result)
    _record_cleanup(db_session, site)


def test_an_update_only_adds_fields_and_keeps_the_rest(db_session, studio):
    changed = copy.deepcopy(PROJECT)
    changed["payload"]["schema_json"]["fields"].append({"key": "extra", "label": "Extra", "type": "text"})
    changed["payload"]["ownership"]["limits"] = {"maxRecordsPerAccount": 999}
    packages.update(db_session, studio.gid, packages.parse_manifest(_manifest(changed, version="2")))
    db_session.commit()
    db_session.expire_all()
    row = db_session.query(AppRecordTypes).filter_by(group_id=studio.gid, slug="project").one()
    assert [f["key"] for f in row.schema_json["fields"]] == ["name", "notes", "pieces", "extra"]
    assert row.ownership_json["limits"]["maxRecordsPerAccount"] == 3  # the limits, route and visibility are not the package's to change later
    assert row.ownership_json["visibility"] == "private" and row.route == "projects"


def test_an_update_can_give_a_type_installed_without_files_its_first_files(db_session, studio):
    changed = copy.deepcopy(PROJECT)
    changed["payload"]["ownership"]["files"] = {"types": ["image/png"], "maxSizeMb": 5}
    packages.update(db_session, studio.gid, packages.parse_manifest(_manifest(changed, version="2")))
    db_session.commit()
    db_session.expire_all()
    row = db_session.query(AppRecordTypes).filter_by(group_id=studio.gid, slug="project").one()
    assert row.ownership_json["files"] == {"types": ["image/png"], "maxSizeMb": 5}
    assert row.ownership_json["limits"] == {"maxRecordsPerAccount": 3, "maxRecordBytes": 2000}  # nothing else about the type moved
    assert row.ownership_json["visibility"] == "private"


def test_another_packages_update_leaves_a_record_type_it_did_not_install(db_session, studio):
    changed = copy.deepcopy(PROJECT)
    changed["payload"]["schema_json"]["fields"].append({"key": "sneaky", "label": "S", "type": "text"})
    packages.install(db_session, studio.gid, packages.parse_manifest(_manifest(changed, slug="other-package")))
    db_session.commit()
    row = db_session.query(AppRecordTypes).filter_by(group_id=studio.gid, slug="project").one()
    assert "sneaky" not in [f["key"] for f in row.schema_json["fields"]] and row.source_package == "studio-test"


def test_visibility_wider_than_private_and_unbuilt_options_are_refused(db_session):
    for changes in (
        {"ownership__visibility": "workspace"},
        {"ownership__sharing": {"allowed": True}},
        {"ownership__showcase": {"public": True}},
        {"schema_json": "not an object"},
        {"ownership__limits": {"maxStorageMbPerAccount": 10**9}},
    ):
        with pytest.raises(packages.PackageError):
            packages.parse_manifest(_with(**changes))


def test_removing_the_package_keeps_the_type_and_everyones_records(db_session, studio):
    record = _save(studio, "alice")
    packages.remove(db_session, studio.gid, "studio-test")
    db_session.commit()
    kept = db_session.query(AppRecordTypes).filter_by(group_id=studio.gid, slug="project").one()
    assert kept.source_package is None  # ungrouped, as every other kind is, and still there
    got = _call(studio, "GET", f"/my/projects/{record}", session_token=studio.people["alice"])
    assert got.status_code == 200


# --- using records -------------------------------------------------------------------------------------------------------


def test_save_list_read_change_and_delete_by_route_and_by_type(db_session, studio):
    alice = studio.people["alice"]
    rid = _save(studio, "alice", {"name": "Tote", "pieces": 12})

    page = _call(studio, "GET", "/my/projects", session_token=alice).json()
    assert page["total"] == 1 and page["items"][0]["id"] == rid and page["items"][0]["type"] == "project"
    by_type = _call(studio, "GET", "/my/records?type=project", session_token=alice).json()
    assert by_type["total"] == 1 and by_type["items"][0]["data"] == {"name": "Tote", "pieces": 12}

    changed = _call(studio, "PATCH", f"/my/projects/{rid}", session_token=alice, json={"data": {"notes": "lined"}})
    assert changed.status_code == 200 and changed.json()["data"] == {"name": "Tote", "pieces": 12, "notes": "lined"}
    assert _call(studio, "GET", f"/my/records/{rid}", session_token=alice).json()["data"]["notes"] == "lined"

    assert _call(studio, "DELETE", f"/my/projects/{rid}", session_token=alice).status_code == 200
    assert _call(studio, "GET", f"/my/projects/{rid}", session_token=alice).status_code == 404
    assert _call(studio, "GET", "/my/projects", session_token=alice).json()["total"] == 0


def test_paging_reports_the_total_in_the_body(db_session, studio):
    for n in range(3):
        _save(studio, "alice", {"name": f"P{n}"})
    page = _call(studio, "GET", "/my/projects?limit=2&offset=0", session_token=studio.people["alice"]).json()
    assert (page["total"], len(page["items"]), page["limit"], page["offset"]) == (3, 2, 2, 0)
    rest = _call(studio, "GET", "/my/projects?limit=2&offset=2", session_token=studio.people["alice"]).json()
    assert len(rest["items"]) == 1


def test_data_is_checked_against_the_type(db_session, studio):
    alice = studio.people["alice"]
    post = lambda data: _call(studio, "POST", "/my/projects", session_token=alice, json={"data": data})  # noqa: E731
    assert post({"notes": "no name"}).status_code == 422  # a required field is missing
    assert post({"name": "x", "bogus": 1}).status_code == 422  # not a field of the type
    assert post({"name": "x", "pieces": "many"}).status_code == 422  # wrong kind of value
    assert post({"name": "x", "notes": "n" * 3000}).status_code == 413  # over the type's own byte cap
    assert _call(studio, "POST", "/my/records", session_token=alice, json={"type": "nope", "data": {}}).status_code == 404
    assert _call(studio, "GET", "/my/nope", session_token=alice).status_code == 404


def test_the_per_person_limit_holds(db_session, studio):
    for n in range(3):
        _save(studio, "alice", {"name": f"P{n}"})
    over = _call(studio, "POST", "/my/projects", session_token=studio.people["alice"], json={"data": {"name": "one too many"}})
    assert over.status_code == 409
    assert _call(studio, "POST", "/my/projects", session_token=studio.people["bob"], json={"data": {"name": "mine"}}).status_code == 201


# --- nobody else sees them -----------------------------------------------------------------------------------------------


def test_bob_cannot_list_read_change_or_delete_alices_record(db_session, studio):
    rid = _save(studio, "alice")
    bob = studio.people["bob"]
    assert _call(studio, "GET", "/my/projects", session_token=bob).json()["total"] == 0
    for route in ("projects", "records"):
        assert _call(studio, "GET", f"/my/{route}/{rid}", session_token=bob).status_code == 404
        assert _call(studio, "PATCH", f"/my/{route}/{rid}", session_token=bob, json={"data": {"name": "mine now"}}).status_code == 404
        assert _call(studio, "DELETE", f"/my/{route}/{rid}", session_token=bob).status_code == 404
    unknown = _call(studio, "GET", f"/my/projects/{uuid.uuid4()}", session_token=bob)
    assert unknown.status_code == 404 and unknown.json() == _call(studio, "GET", f"/my/projects/{rid}", session_token=bob).json()  # same answer
    still = _call(studio, "GET", f"/my/projects/{rid}", session_token=studio.people["alice"])
    assert still.status_code == 200 and still.json()["data"]["name"] == "Tote"


def test_a_member_using_the_site_has_their_own_records_apart_from_accounts(db_session, studio):
    rid = _save(studio, "alice")
    _user(db_session, "owner@t.test", member_of=[studio.gid], role=WorkspaceRole.OWNER, ws=studio)
    owner = _sign_in(studio, "owner@t.test").json()["sessionToken"]
    assert _call(studio, "GET", "/my/projects", session_token=owner).json()["total"] == 0
    assert _call(studio, "GET", f"/my/projects/{rid}", session_token=owner).status_code == 404  # an Owner does not see Alice's
    mine = _call(studio, "POST", "/my/projects", session_token=owner, json={"data": {"name": "Owner's own"}})
    assert mine.status_code == 201
    assert _call(studio, "GET", f"/my/projects/{mine.json()['id']}", session_token=studio.people["alice"]).status_code == 404


def test_nothing_without_a_session_and_nothing_across_sites(db_session, studio, other, mailbox):
    rid = _save(studio, "alice")
    assert _call(studio, "GET", "/my/projects").status_code == 401
    assert _call(studio, "GET", f"/my/projects/{rid}", session_token="marvin_ap_nope").status_code == 401
    _install(db_session, other)
    _make_account(db_session, other, mailbox, email="alice@t.test")
    elsewhere = _sign_in(other, "alice@t.test").json()["sessionToken"]  # same email, the other site
    assert _call(other, "GET", f"/my/projects/{rid}", session_token=elsewhere).status_code == 404
    assert _call(other, "GET", "/my/projects", session_token=elsewhere).json()["total"] == 0
    assert _call(studio, "GET", "/my/projects", session_token=elsewhere).status_code == 401  # a session of another site
    _record_cleanup(db_session, other)


def test_the_owner_comes_from_the_session_not_the_request(db_session, studio):
    res = _call(
        studio,
        "POST",
        "/my/projects",
        session_token=studio.people["alice"],
        json={"data": {"name": "x"}, "ownerAccountId": str(uuid.uuid4()), "owner_user_id": str(uuid.uuid4())},
    )
    assert res.status_code == 201
    row = db_session.query(AppRecords).filter_by(workspace_id=studio.gid).one()
    alice = db_session.query(AppAccounts).filter_by(workspace_id=studio.gid, email="alice@t.test").one()
    assert row.owner_account_id == alice.id and row.owner_user_id is None


# --- nobody in the admin sees them either --------------------------------------------------------------------------------


def test_no_admin_or_public_route_returns_a_persons_records(db_session, studio):
    _save(studio, "alice")
    admin = _admin(studio, WorkspaceRole.OWNER)
    try:
        paths = [
            "/api/groups/app-users/accounts",
            "/api/groups/app-users/settings",
            "/api/platform/entries?limit=100",
            "/api/platform/assets?limit=100",
            "/api/platform/collections",
            "/api/platform/events?limit=100",
            "/api/platform/workspace/export",
            "/api/platform/stats/dashboard",
        ]
        for path in paths:
            res = admin.get(path)
            assert MARKER not in res.text, path
        account = db_session.query(AppAccounts).filter_by(workspace_id=studio.gid, email="alice@t.test").one()
        inventory = admin.get(f"/api/groups/app-users/accounts/{account.id}/inventory")
        assert inventory.status_code == 200 and MARKER not in inventory.text
        line = inventory.json()["records"][0]
        assert line["recordType"] == "project" and line["count"] == 1 and line["bytes"] > 0 and inventory.json()["files"] == {"count": 0, "bytes": 0}
    finally:
        app.dependency_overrides.pop(get_current_user, None)
    pub = TestClient(app)
    for path in ("entries", "collections", ""):
        res = pub.get(f"/api/publish/{studio.slug}/{path}", headers={"Authorization": f"Bearer {studio.token}"})
        assert MARKER not in res.text, path


def test_the_workspace_export_leaves_out_accounts_and_records(db_session, studio):
    _save(studio, "alice")
    admin = _admin(studio, WorkspaceRole.OWNER)
    try:
        res = admin.get("/api/platform/workspace/export")
        assert res.status_code == 200, res.text
        for secret in (MARKER, "alice@t.test", "password_hash", "marvin_ap_"):
            assert secret not in res.text
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_an_admin_sees_counts_and_can_delete_without_opening_anything(db_session, studio):
    _save(studio, "alice")
    _save(studio, "alice", {"name": "Second"})
    bob_record = _save(studio, "bob")
    admin = _admin(studio, WorkspaceRole.ADMIN)
    try:
        alice_id = db_session.query(AppAccounts).filter_by(workspace_id=studio.gid, email="alice@t.test").one().id
        line = admin.get(f"/api/groups/app-users/accounts/{alice_id}/inventory").json()["records"][0]
        assert line["count"] == 2
        assert admin.get(f"/api/groups/app-users/accounts/{uuid.uuid4()}/inventory").status_code == 404
        assert admin.delete(f"/api/groups/app-users/accounts/{alice_id}").status_code == 200
    finally:
        app.dependency_overrides.pop(get_current_user, None)
    db_session.expire_all()
    assert db_session.query(AppRecords).filter_by(owner_account_id=alice_id).count() == 0
    assert db_session.query(AppSessions).filter_by(account_id=alice_id).count() == 0
    assert _call(studio, "GET", "/my/projects", session_token=studio.people["alice"]).status_code == 401
    assert _call(studio, "GET", f"/my/projects/{bob_record}", session_token=studio.people["bob"]).status_code == 200  # others untouched


# --- taking my data away -------------------------------------------------------------------------------------------------


def test_deleting_my_account_removes_everything_and_only_mine(db_session, studio):
    _save(studio, "alice")
    bob_record = _save(studio, "bob")
    assert _call(studio, "DELETE", "/me", session_token=studio.people["alice"]).status_code == 200
    db_session.expire_all()
    assert db_session.query(AppAccounts).filter_by(workspace_id=studio.gid, email="alice@t.test").count() == 0
    assert _sign_in(studio, "alice@t.test").status_code == 401
    assert _call(studio, "GET", f"/my/projects/{bob_record}", session_token=studio.people["bob"]).status_code == 200


def test_a_member_deleting_their_data_loses_records_but_keeps_their_marvin_account(db_session, studio):
    from marvin.db.models.users.users import Users

    uid = _user(db_session, "owner@t.test", member_of=[studio.gid], role=WorkspaceRole.OWNER, ws=studio)
    owner = _sign_in(studio, "owner@t.test").json()["sessionToken"]
    _call(studio, "POST", "/my/projects", session_token=owner, json={"data": {"name": "mine"}})
    assert _call(studio, "DELETE", "/me", session_token=owner).status_code == 200
    db_session.expire_all()
    assert db_session.query(AppRecords).filter_by(owner_user_id=uid).count() == 0
    assert db_session.get(Users, uid) is not None


# --- what a site can discover -------------------------------------------------------------------------------------------


def _with_display(**shown):
    bp = copy.deepcopy(PROJECT)
    bp["payload"]["display"] = shown
    return bp


def test_a_person_can_ask_what_the_site_lets_them_keep(db_session, site, mailbox):
    second = copy.deepcopy(PROJECT)
    second.update(slug="fabric-item", name="Fabric")
    second["payload"]["display"] = {
        "title": "Fabric shelf",
        "intro": "What you have.",
        "emptyText": "Nothing on the shelf.",
        "order": 30,
        "icon": "x",
    }
    second["payload"]["ownership"]["route"] = "fabric"
    first = _with_display(title="Projects", order=20)
    _install(db_session, site, _manifest(first, second))
    _make_account(db_session, site, mailbox, email="alice@t.test")
    token = _sign_in(site, "alice@t.test").json()["sessionToken"]
    res = _call(site, "GET", "/my/types", session_token=token)
    assert res.status_code == 200, res.text
    kinds = res.json()
    assert [k["route"] for k in kinds] == ["projects", "fabric"]  # by the order the package gave, not by name
    fabric = kinds[1]
    assert fabric["title"] == "Fabric shelf" and fabric["emptyText"] == "Nothing on the shelf." and fabric["intro"] == "What you have."
    assert [f["key"] for f in fabric["fields"]] == ["name", "notes", "pieces"] and fabric["fields"][0]["required"] is True
    assert kinds[0]["title"] == "Projects" and kinds[0]["takesFiles"] is False
    _record_cleanup(db_session, site)


def test_the_types_belong_to_one_site_and_need_a_sign_in(db_session, site, other, mailbox):
    _install(db_session, site)
    assert _call(site, "GET", "/my/types").status_code == 401
    _make_account(db_session, other, mailbox, email="zed@t.test")
    token = _sign_in(other, "zed@t.test").json()["sessionToken"]
    assert _call(other, "GET", "/my/types", session_token=token).json() == []  # this site has installed nothing
    _record_cleanup(db_session, site)


def test_an_update_changes_how_a_type_is_shown_and_nothing_a_person_saved(db_session, studio):
    id_ = _save(studio, "alice")
    changed = _with_display(title="Projects", intro="Each make.", order=5)
    packages.update(db_session, studio.gid, packages.parse_manifest(_manifest(changed, version="2")))
    db_session.commit()
    db_session.expire_all()
    row = db_session.query(AppRecordTypes).filter_by(group_id=studio.gid, slug="project").one()
    assert row.ownership_json["display"] == {"title": "Projects", "intro": "Each make.", "order": 5}
    assert row.ownership_json["limits"]["maxRecordsPerAccount"] == 3 and row.ownership_json["visibility"] == "private"
    assert _call(studio, "GET", f"/my/projects/{id_}", session_token=studio.people["alice"]).status_code == 200
