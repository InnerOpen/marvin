# ruff: noqa: F811
"""Private files on a site: where the bytes live, who can fetch them, and when they go.

The bytes must never be under the public ``/assets`` root; only their owner can download or delete them; a record can only name its
owner's own files; and every way of removing a record, a person, an account or a workspace removes the bytes as well.
"""

import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from pytest import fixture

from marvin.app import app
from marvin.core.config import get_app_dirs
from marvin.core.dependencies import get_current_user
from marvin.db.models.app_users import AppAccounts, AppFiles, AppRecordTypes
from marvin.db.models.users.roles import WorkspaceRole
from marvin.services.app_users import private_files
from marvin.services.blueprints import packages
from tests.test_app_records import MARKER, PROJECT, _install, _manifest, _record_cleanup, _save, _with, studio  # noqa: F401
from tests.test_app_users import _admin, _call, _close, _make_account, _sign_in, _site, _user, mailbox, other, site  # noqa: F401

PDF = b"%PDF-1.4 " + MARKER.encode() + b" " + os.urandom(64)

FILES_TYPE = {
    "kind": "record_type",
    "slug": "project",
    "name": "Project",
    "payload": {
        "name": "Project",
        "schema_json": {
            "fields": [
                {"key": "name", "label": "Name", "type": "text", "required": True},
                {"key": "bundle", "label": "Bundle", "type": "asset"},
                {"key": "parts", "label": "Parts", "type": "asset-list"},
            ]
        },
        "ownership": {
            "visibility": "private",
            "route": "projects",
            "files": {"types": ["application/pdf", "application/octet-stream"], "maxSizeMb": 1},
            "limits": {"maxStorageMbPerAccount": 2},
        },
    },
}


@fixture
def vault(db_session, site, mailbox):
    """A site whose record type takes files, with Alice and Bob signed in."""
    _install(db_session, site, _manifest(FILES_TYPE))
    people = {}
    for name in ("alice", "bob"):
        _make_account(db_session, site, mailbox, email=f"{name}@t.test")
        people[name] = _sign_in(site, f"{name}@t.test").json()["sessionToken"]
    site.people = people
    yield site
    private_files.remove_workspace_files(db_session, site.gid)
    _record_cleanup(db_session, site)


def _upload(site, who, data=PDF, name="pattern.pdf", ctype="application/pdf", type="project"):
    h = {"Authorization": f"Bearer {site.token}", "X-App-Session": site.people[who]}
    return TestClient(app).post(f"/api/app-users/{site.slug}/my/files?type={type}", files={"file": (name, data, ctype)}, headers=h)


def _file(site, who, **kw):
    res = _upload(site, who, **kw)
    assert res.status_code == 201, res.text
    return res.json()["id"]


def _download(site, who, file_id):
    return _call(site, "GET", f"/my/files/{file_id}", session_token=site.people[who])


def _project(site, who, **data):
    return _call(site, "POST", "/my/projects", session_token=site.people[who], json={"data": {"name": "P", **data}})


def _bytes_on_disk(site, file_id) -> bool:
    return private_files.path_of(site.gid, file_id) is not None


# --- declaring ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "files, why",
    [
        (None, "ownership.files"),
        ({"types": []}, "ownership.files"),
        ({"types": ["pdf"]}, "ownership.files"),
        ({"types": ["application/pdf"], "maxSizeMb": 101}, "ownership.files"),
        ({"types": ["application/pdf"], "maxSizeMb": 0}, "ownership.files"),
        ({"types": ["application/pdf"], "surprise": 1}, "ownership.files"),
    ],
)
def test_file_fields_need_a_sound_files_declaration(files, why):
    import copy

    bad = copy.deepcopy(FILES_TYPE)
    if files is None:
        bad["payload"]["ownership"].pop("files")
    else:
        bad["payload"]["ownership"]["files"] = files
    with pytest.raises(Exception) as e:
        packages.parse_manifest(_manifest(bad))
    assert why in str(e.value)


# --- where the bytes are --------------------------------------------------------------------------------------------------


def test_the_bytes_are_never_under_the_public_asset_root_or_served_there(db_session, vault):
    fid = _file(vault, "alice")
    path = private_files.path_of(vault.gid, fid)
    public = os.path.normpath(get_app_dirs().ASSETS_DIR)
    assert path is not None and not os.path.normpath(path).startswith(public + os.sep)
    http = TestClient(app)
    for url in (f"/assets/{vault.gid}/{fid}", f"/assets/app_private/{vault.gid}/{fid}", f"/assets/../app_private/{vault.gid}/{fid}"):
        assert http.get(url).status_code in (404, 400), url


def test_a_private_folder_inside_the_public_root_is_refused(db_session, vault, monkeypatch):
    from marvin.core.config import get_app_settings

    monkeypatch.setattr(get_app_settings(), "STORAGE_LOCAL_ROOT", get_app_dirs().DATA_DIR)  # the public mount would now cover it
    res = _upload(vault, "alice")
    assert res.status_code == 500 and "not set up safely" in res.text
    assert db_session.query(AppFiles).filter_by(workspace_id=vault.gid).count() == 0


# --- upload and download --------------------------------------------------------------------------------------------------


def test_upload_attach_and_download_the_same_bytes_as_an_attachment(db_session, vault):
    fid = _file(vault, "alice", name="C:\\fakepath\\../my pattern.pdf")
    made = db_session.get(AppFiles, fid)
    assert made.name == "my pattern.pdf" and made.record_id is None and made.size_bytes == len(PDF)
    saved = _project(vault, "alice", bundle=fid)
    assert saved.status_code == 201, saved.text
    db_session.expire_all()
    assert str(db_session.get(AppFiles, fid).record_id) == saved.json()["id"]

    got = _download(vault, "alice", fid)
    assert got.status_code == 200 and got.content == PDF
    assert got.headers["content-disposition"].startswith("attachment")
    assert got.headers["x-content-type-options"] == "nosniff" and got.headers["cache-control"] == "private, no-store"
    assert "sandbox" in got.headers["content-security-policy"]


def test_what_is_accepted(db_session, vault):
    assert _upload(vault, "alice", ctype="text/html").status_code == 415
    assert _upload(vault, "alice", data=b"x" * (1024 * 1024 + 10)).status_code == 413  # over the type's 1 MB, while it arrives
    assert _upload(vault, "alice", type="nope").status_code == 404
    assert db_session.query(AppFiles).filter_by(workspace_id=vault.gid).count() == 0
    assert not list((private_files.root() / str(vault.gid)).glob("*")) if (private_files.root() / str(vault.gid)).exists() else True  # no part files


def test_a_newer_package_teaches_the_type_more_kinds_of_file_and_nothing_else(db_session, vault):
    import copy

    assert _upload(vault, "alice", data=b"avif", name="a.avif", ctype="image/avif").status_code == 415
    newer = copy.deepcopy(FILES_TYPE)
    newer["payload"]["ownership"]["files"] = {"types": ["image/avif", "application/pdf"], "maxSizeMb": 50}  # a new type, an old one, a bigger size
    newer["payload"]["ownership"]["limits"] = {"maxStorageMbPerAccount": 900}
    packages.update(db_session, vault.gid, packages.parse_manifest(_manifest(newer, version="2")))
    db_session.commit()
    db_session.expire_all()
    stored = db_session.query(AppRecordTypes).filter_by(group_id=vault.gid, slug="project").one().ownership_json
    assert stored["files"] == {
        "types": ["application/pdf", "application/octet-stream", "image/avif"],
        "maxSizeMb": 1,
    }  # added, none removed, size kept
    assert stored["limits"]["maxStorageMbPerAccount"] == 2
    assert _upload(vault, "alice", data=b"avif", name="a.avif", ctype="image/avif").status_code == 201
    assert _upload(vault, "alice", ctype="application/octet-stream").status_code == 201  # what it took before, it still takes
    assert _upload(vault, "alice", ctype="text/html").status_code == 415


PNG = b"\x89PNG\r\n\x1a\n" + MARKER.encode() + os.urandom(32)


def _project_taking_files(**ownership):
    """The plain project type of the records tests, a newer version of it with an images field and file support."""
    import copy

    newer = copy.deepcopy(PROJECT)
    newer["payload"]["schema_json"]["fields"].append({"key": "images", "label": "Images", "type": "asset-list"})
    newer["payload"]["ownership"]["files"] = {"types": ["image/png", "application/pdf"], "maxSizeMb": 1}
    newer["payload"]["ownership"]["limits"] = {"maxRecordsPerAccount": 999, "maxStorageMbPerAccount": 2}
    newer["payload"]["ownership"].update(ownership)
    return newer


def test_an_update_gives_a_type_installed_without_files_its_first_files_and_keeps_what_people_saved(db_session, studio):
    rid = _save(studio, "alice")  # saved before the type could take a file
    mine = studio.people["alice"]
    before = _call(studio, "GET", f"/my/records/{rid}", session_token=mine).json()
    assert _upload(studio, "alice", data=PNG, name="a.png", ctype="image/png").status_code == 409  # "does not take files"

    result = packages.update(db_session, studio.gid, packages.parse_manifest(_manifest(_project_taking_files(), version="2")))
    db_session.commit()
    db_session.expire_all()
    assert "now takes files (image/png, application/pdf, up to 1 MB each; every file private to its owner)" in str(result)

    row = db_session.query(AppRecordTypes).filter_by(group_id=studio.gid, slug="project").one()
    assert row.ownership_json["files"] == {"types": ["image/png", "application/pdf"], "maxSizeMb": 1}
    assert row.ownership_json["limits"] == {
        "maxRecordsPerAccount": 3,
        "maxRecordBytes": 2000,
        "maxStorageMbPerAccount": 2,
    }  # the cap added, none changed
    assert row.ownership_json["visibility"] == "private" and row.route == "projects"
    assert [f["key"] for f in row.schema_json["fields"]] == ["name", "notes", "pieces", "images"]
    assert _call(studio, "GET", f"/my/records/{rid}", session_token=mine).json() == before  # the old record, as it was

    fid = _file(studio, "alice", data=PNG, name="a.png", ctype="image/png")  # now it takes one, for the OLD record too
    patched = _call(studio, "PATCH", f"/my/records/{rid}", session_token=mine, json={"data": {"images": [fid]}})
    assert patched.status_code == 200, patched.text
    db_session.expire_all()
    assert str(db_session.get(AppFiles, fid).record_id) == rid
    assert _download(studio, "alice", fid).content == PNG


def test_a_file_on_a_type_that_was_given_files_is_served_to_its_owner_only(db_session, studio):
    packages.update(db_session, studio.gid, packages.parse_manifest(_manifest(_project_taking_files(), version="2")))
    db_session.commit()
    rid = _save(studio, "alice")
    fid = _file(studio, "alice", data=PNG, name="a.png", ctype="image/png")
    assert _call(studio, "PATCH", f"/my/records/{rid}", session_token=studio.people["alice"], json={"data": {"images": [fid]}}).status_code == 200

    assert _download(studio, "alice", fid).status_code == 200
    assert _download(studio, "bob", fid).status_code == 404  # not "forbidden": a stranger learns nothing about it
    assert _call(studio, "GET", "/my/files", session_token=studio.people["bob"]).json()["items"] == []
    assert [f["id"] for f in _call(studio, "GET", "/my/files", session_token=studio.people["alice"]).json()["items"]] == [fid]
    bob_record = _save(studio, "bob")
    taken = _call(studio, "PATCH", f"/my/records/{bob_record}", session_token=studio.people["bob"], json={"data": {"images": [fid]}})
    assert taken.status_code >= 400 and _download(studio, "bob", fid).status_code == 404  # nor can he name it in his own record
    assert "/assets/" not in _download(studio, "alice", fid).headers.get("location", "")  # never a public address


def test_a_preview_says_an_update_would_turn_files_on_and_changes_nothing(db_session, studio):
    outcome = packages.update(db_session, studio.gid, packages.parse_manifest(_manifest(_project_taking_files(), version="2")), preview_only=True)
    assert "now takes files" in str(outcome)
    db_session.expire_all()
    row = db_session.query(AppRecordTypes).filter_by(group_id=studio.gid, slug="project").one()
    assert "files" not in row.ownership_json and "images" not in [f["key"] for f in row.schema_json["fields"]]


def test_a_type_that_was_given_files_is_never_taken_back_or_made_smaller_by_a_later_package(db_session, studio):
    import copy

    packages.update(db_session, studio.gid, packages.parse_manifest(_manifest(_project_taking_files(), version="2")))
    db_session.commit()
    smaller = copy.deepcopy(_project_taking_files())
    smaller["payload"]["ownership"]["files"] = {"types": ["application/pdf"], "maxSizeMb": 1}
    smaller["payload"]["ownership"]["limits"] = {"maxStorageMbPerAccount": 1}
    packages.update(db_session, studio.gid, packages.parse_manifest(_manifest(smaller, version="3")))
    db_session.commit()
    db_session.expire_all()
    stored = db_session.query(AppRecordTypes).filter_by(group_id=studio.gid, slug="project").one().ownership_json
    assert stored["files"] == {"types": ["image/png", "application/pdf"], "maxSizeMb": 1}
    assert stored["limits"]["maxStorageMbPerAccount"] == 2
    assert _upload(studio, "alice", data=PNG, name="a.png", ctype="image/png").status_code == 201


def test_an_update_never_takes_a_type_away(db_session, vault):
    import copy

    fewer = copy.deepcopy(FILES_TYPE)
    fewer["payload"]["ownership"]["files"] = {"types": ["application/pdf"], "maxSizeMb": 1}
    packages.update(db_session, vault.gid, packages.parse_manifest(_manifest(fewer, version="2")))
    db_session.commit()
    db_session.expire_all()
    stored = db_session.query(AppRecordTypes).filter_by(group_id=vault.gid, slug="project").one().ownership_json
    assert stored["files"]["types"] == ["application/pdf", "application/octet-stream"]
    assert _upload(vault, "alice", ctype="application/octet-stream").status_code == 201


def test_the_per_person_file_space_holds(db_session, vault):
    big = b"x" * (1024 * 1024 - 100)
    _file(vault, "alice", data=big)
    _file(vault, "alice", data=big)
    assert _upload(vault, "alice", data=big).status_code in (409, 413)
    assert _upload(vault, "bob", data=big).status_code == 201  # Bob has his own space


# --- nobody else ----------------------------------------------------------------------------------------------------------


def test_bob_cannot_download_delete_or_use_alices_file(db_session, vault):
    fid = _file(vault, "alice")
    assert _download(vault, "bob", fid).status_code == 404
    assert _call(vault, "DELETE", f"/my/files/{fid}", session_token=vault.people["bob"]).status_code == 404
    taking = _project(vault, "bob", bundle=fid)
    assert taking.status_code == 422
    assert _download(vault, "alice", fid).content == PDF
    assert (
        _call(vault, "GET", f"/my/files/{uuid.uuid4()}", session_token=vault.people["bob"]).json() == _download(vault, "bob", fid).json()
    )  # same answer


def test_a_file_belongs_to_one_record_and_a_made_up_id_is_refused(db_session, vault):
    fid = _file(vault, "alice")
    assert _project(vault, "alice", bundle=fid).status_code == 201
    assert _project(vault, "alice", bundle=fid).status_code == 422  # already in a record
    assert _project(vault, "alice", bundle=str(uuid.uuid4())).status_code == 422
    assert _project(vault, "alice", bundle="not-an-id").status_code == 422


def test_no_admin_route_returns_file_contents(db_session, vault):
    _file(vault, "alice")
    admin = _admin(vault, WorkspaceRole.OWNER)
    try:
        for path in (
            "/api/platform/assets?limit=100",
            "/api/groups/app-users/accounts",
            "/api/platform/workspace/export",
            "/api/platform/events?limit=100",
        ):
            assert MARKER not in admin.get(path).text, path
    finally:
        app.dependency_overrides.pop(get_current_user, None)


# --- going away -----------------------------------------------------------------------------------------------------------


def test_changing_and_deleting_a_record_remove_its_files_bytes_and_all(db_session, vault):
    first, second = _file(vault, "alice"), _file(vault, "alice")
    rid = _project(vault, "alice", bundle=first).json()["id"]
    swapped = _call(vault, "PATCH", f"/my/projects/{rid}", session_token=vault.people["alice"], json={"data": {"bundle": second}})
    assert swapped.status_code == 200
    db_session.expire_all()
    assert db_session.get(AppFiles, first) is None and not _bytes_on_disk(vault, first)
    assert _bytes_on_disk(vault, second)

    assert _call(vault, "DELETE", f"/my/files/{second}", session_token=vault.people["alice"]).status_code == 409  # in use
    assert _call(vault, "DELETE", f"/my/projects/{rid}", session_token=vault.people["alice"]).status_code == 200
    db_session.expire_all()
    assert db_session.get(AppFiles, second) is None and not _bytes_on_disk(vault, second)


def test_an_unused_file_can_be_deleted(db_session, vault):
    fid = _file(vault, "alice")
    assert _call(vault, "DELETE", f"/my/files/{fid}", session_token=vault.people["alice"]).status_code == 200
    assert not _bytes_on_disk(vault, fid)


def test_deleting_my_account_and_an_admin_deleting_an_account_remove_the_bytes(db_session, vault):
    mine, bobs = _file(vault, "alice"), _file(vault, "bob")
    _project(vault, "alice", bundle=mine)
    assert _call(vault, "DELETE", "/me", session_token=vault.people["alice"]).status_code == 200
    assert not _bytes_on_disk(vault, mine) and _bytes_on_disk(vault, bobs)

    admin = _admin(vault, WorkspaceRole.ADMIN)
    try:
        bob_id = db_session.query(AppAccounts).filter_by(workspace_id=vault.gid, email="bob@t.test").one().id
        assert admin.delete(f"/api/groups/app-users/accounts/{bob_id}").status_code == 200
    finally:
        app.dependency_overrides.pop(get_current_user, None)
    assert not _bytes_on_disk(vault, bobs)


def test_a_member_deleting_their_data_and_a_user_deletion_remove_their_files(db_session, vault):
    uid = _user(db_session, "owner@t.test", member_of=[vault.gid], role=WorkspaceRole.OWNER, ws=vault)
    vault.people["owner"] = _sign_in(vault, "owner@t.test").json()["sessionToken"]
    kept, deleted = _file(vault, "owner"), _file(vault, "owner")
    _project(vault, "owner", bundle=kept)
    private_files.remove_user_files(db_session, uid)  # what the admin's user deletion calls before the rows cascade away
    db_session.commit()  # the bytes go when the delete commits
    assert not _bytes_on_disk(vault, kept) and not _bytes_on_disk(vault, deleted)


def test_deleting_a_workspace_removes_all_its_files(db_session, vault):
    fid = _file(vault, "alice")
    private_files.remove_workspace_files(db_session, vault.gid)
    db_session.commit()
    assert not _bytes_on_disk(vault, fid)
    assert db_session.query(AppFiles).filter_by(workspace_id=vault.gid).count() == 0
    assert not (private_files.root() / str(vault.gid)).exists()


def test_the_sweep_removes_old_unattached_uploads_and_bytes_with_no_row(db_session, vault):
    old, fresh = _file(vault, "alice"), _file(vault, "alice")
    attached = _file(vault, "alice")
    _project(vault, "alice", bundle=attached)
    db_session.query(AppFiles).filter(AppFiles.id.in_([old, attached])).update(
        {"created_at": datetime.now(UTC) - timedelta(days=2)}, synchronize_session=False
    )
    db_session.commit()
    stray = private_files.root() / str(vault.gid) / str(uuid.uuid4())
    stray.write_bytes(b"left behind")
    young = private_files.root() / str(vault.gid) / str(uuid.uuid4())
    young.write_bytes(b"maybe an upload still arriving")
    os.utime(stray, (0, 0))  # long settled
    assert private_files.sweep(db_session) >= 2
    assert not _bytes_on_disk(vault, old) and _bytes_on_disk(vault, fresh) and _bytes_on_disk(vault, attached) and not stray.exists()
    assert young.exists()  # too new to judge
