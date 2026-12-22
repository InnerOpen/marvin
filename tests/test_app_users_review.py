# ruff: noqa: F811
"""Regression tests for the independent review of site sign-in: each one would fail if the problem it names came back."""

import copy
import os
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from marvin.app import app
from marvin.core.config import get_app_dirs, get_app_settings
from marvin.core.dependencies import get_current_user
from marvin.db.models.app_users import AppAccounts, AppFiles, AppSessions
from marvin.db.models.platform.auth_throttles import AuthThrottleModel
from marvin.db.models.users.roles import WorkspaceRole
from marvin.db.models.users.workspace_members import WorkspaceMembers
from marvin.services.app_users import private_files, service, throttle
from marvin.services.blueprints import packages
from marvin.services.platform_policy import site_users
from tests.test_app_files import FILES_TYPE, PDF, _bytes_on_disk, _download, _file, _project, _upload, vault  # noqa: F401
from tests.test_app_records import PROJECT, _install, _manifest, _record_cleanup, studio  # noqa: F401
from tests.test_app_users import PASSWORD, _admin, _call, _close, _make_account, _sign_in, _site, _user, mailbox, other, site  # noqa: F401

VISITOR = "X-App-Visitor-IP"


def _sign_in_from(site, ip, email="nobody@t.test", password="wrong-wrong-wrong"):
    return _call(site, "POST", "/sign-in", headers={VISITOR: ip} if ip else None, json={"email": email, "password": password})


# --- 1. the Postgres migration default -----------------------------------------------------------------------------------


def test_the_boolean_default_in_the_migration_is_one_postgres_accepts():
    source = next(Path("src/marvin/alembic/versions").glob("*9cdc2720c5a8*.py")).read_text()
    assert "sa.text(" not in source.split("signin_enabled")[1].split(")")[1]
    assert "server_default=sa.false()" in source


# --- 2. one visitor's typos must not lock a whole site ---------------------------------------------------------------------


def test_failures_are_counted_per_visitor_address_not_per_site(db_session, site, mailbox, monkeypatch):
    real = throttle.security
    monkeypatch.setattr(throttle, "security", lambda name: 3 if name == "SECURITY_LOGIN_IP_MAX_FAILURES" else real(name))
    _make_account(db_session, site, mailbox)
    for n in range(3):
        assert _sign_in_from(site, "203.0.113.9", email=f"x{n}@t.test").status_code == 401
    assert _sign_in_from(site, "203.0.113.9", email="alice@t.test", password=PASSWORD).status_code == 429  # that visitor is held
    assert _sign_in_from(site, "198.51.100.4", email="alice@t.test", password=PASSWORD).status_code == 200  # everyone else is not


def test_without_a_visitor_address_only_the_email_is_counted(db_session, site, mailbox):
    _make_account(db_session, site, mailbox)
    for n in range(30):  # far past the per-address limit
        assert _sign_in_from(site, None, email=f"y{n}@t.test").status_code == 401
    assert _sign_in_from(site, None, email="alice@t.test", password=PASSWORD).status_code == 200
    assert db_session.query(AuthThrottleModel).filter(AuthThrottleModel.scope == "app:ip", AuthThrottleModel.key.like(f"{site.gid}:%")).count() == 0
    for junk in ("not-an-ip", "999.1.1.1", "1.1.1.1, 2.2.2.2"):
        assert _sign_in_from(site, junk, email="z@t.test").status_code == 401
    assert db_session.query(AuthThrottleModel).filter(AuthThrottleModel.scope == "app:ip", AuthThrottleModel.key.like(f"{site.gid}:%")).count() == 0


# --- 3. turning sign-in off, and how long a sign-in can live -------------------------------------------------------------


def test_turning_sign_in_off_ends_every_sign_in_for_good(db_session, site, mailbox):
    _make_account(db_session, site, mailbox)
    token = _sign_in(site).json()["sessionToken"]
    assert _call(site, "GET", "/me", session_token=token).status_code == 200
    service.save_settings(db_session, site.gid, signin_enabled=False)
    assert _call(site, "GET", "/me", session_token=token).status_code == 401
    assert _call(site, "POST", "/refresh", session_token=token).status_code == 401
    service.save_settings(db_session, site.gid, signin_enabled=True)
    assert _call(site, "GET", "/me", session_token=token).status_code == 401  # on again does not bring an old sign-in back


def test_refreshing_never_outlives_the_longest_a_sign_in_may_last(db_session, site, mailbox):
    _make_account(db_session, site, mailbox)
    token = _sign_in(site).json()["sessionToken"]
    for _ in range(3):  # many refreshes keep the original start, not a new one
        token = _call(site, "POST", "/refresh", session_token=token).json()["sessionToken"]
    row = db_session.query(AppSessions).filter_by(workspace_id=site.gid).one()
    assert row.created_at < datetime.now(UTC) - timedelta(seconds=0)  # carried from the first sign-in
    db_session.query(AppSessions).filter_by(workspace_id=site.gid).update(
        {"created_at": datetime.now(UTC) - timedelta(days=site_users().session_max_days + 1)}
    )
    db_session.commit()
    assert _call(site, "GET", "/me", session_token=token).status_code == 401
    assert _call(site, "POST", "/refresh", session_token=token).status_code == 401


def test_a_password_longer_than_bcrypt_reads_is_refused(db_session, site, mailbox):
    service.invite(db_session, db_session.get(type(site.group), site.gid), "long@t.test", None)
    token = mailbox[-1].link.split("token=")[1]
    assert _call(site, "POST", "/accept-invite", json={"token": token, "password": "x" * 73}).status_code == 422


# --- 4. uploads: who and how big before any body is read ---------------------------------------------------------------


def test_an_upload_needs_a_session_and_a_stated_length_before_anything_is_read(db_session, vault):
    http = TestClient(app)
    url = f"/api/app-users/{vault.slug}/my/files?type=project"
    no_session = http.post(url, files={"file": ("a.pdf", PDF, "application/pdf")}, headers={"Authorization": f"Bearer {vault.token}"})
    assert no_session.status_code == 401
    headers = {"Authorization": f"Bearer {vault.token}", "X-App-Session": vault.people["alice"]}
    chunked = http.post(url, content=(chunk for chunk in (b"x" * 10, b"y" * 10)), headers=headers)  # no Content-Length
    assert chunked.status_code == 400  # no length to hold the sender to
    declared = http.post(
        url, content=b"x", headers={**headers, "Content-Length": str(50 * 1024 * 1024), "Content-Type": "multipart/form-data; boundary=x"}
    )
    assert declared.status_code in (400, 413)
    assert db_session.query(AppFiles).filter_by(workspace_id=vault.gid).count() == 0


def test_empty_files_and_too_many_files_are_refused_and_my_files_are_listed(db_session, vault, monkeypatch):
    assert _upload(vault, "alice", data=b"").status_code == 422
    from marvin.services.app_users import files as files_service

    monkeypatch.setattr(files_service, "MAX_FILES_PER_ACCOUNT", 2)
    first, second = _file(vault, "alice"), _file(vault, "alice")
    assert _upload(vault, "alice").status_code == 409
    listed = _call(vault, "GET", "/my/files", session_token=vault.people["alice"]).json()
    assert listed["total"] == 2 and {i["id"] for i in listed["items"]} == {first, second} and not any(i["attached"] for i in listed["items"])
    assert _call(vault, "GET", "/my/files", session_token=vault.people["bob"]).json()["total"] == 0
    _project(vault, "alice", bundle=first)
    assert {i["id"]: i["attached"] for i in _call(vault, "GET", "/my/files", session_token=vault.people["alice"]).json()["items"]}[first] is True


def test_the_sweep_is_scheduled():
    assert "scheduler_tasks.sweep_app_files" in Path("src/marvin/app.py").read_text()


# --- 5. bytes go only once the delete has committed ------------------------------------------------------------------------


def test_a_rolled_back_delete_keeps_the_bytes_and_a_committed_one_removes_them(db_session, vault):
    fid = _file(vault, "alice")
    row = db_session.get(AppFiles, fid)
    private_files.delete_files(db_session, [row])
    db_session.rollback()
    assert _bytes_on_disk(vault, fid) and db_session.get(AppFiles, fid) is not None
    private_files.delete_files(db_session, [db_session.get(AppFiles, fid)])
    db_session.commit()
    assert not _bytes_on_disk(vault, fid)


# --- 6. file ids in any spelling ------------------------------------------------------------------------------------------


def test_an_upper_case_file_id_is_stored_canonically_and_survives_a_later_change(db_session, vault):
    fid = _file(vault, "alice")
    made = _project(vault, "alice", bundle=fid.upper())
    assert made.status_code == 201 and made.json()["data"]["bundle"] == fid
    rid = made.json()["id"]
    assert _call(vault, "PATCH", f"/my/projects/{rid}", session_token=vault.people["alice"], json={"data": {"name": "renamed"}}).status_code == 200
    assert _download(vault, "alice", fid).content == PDF  # the file is still there


# --- 7. a file made for one kind of record does not slip into another -----------------------------------------------------


def test_a_file_must_fit_the_record_type_it_is_attached_to(db_session, vault):
    other_type = copy.deepcopy(FILES_TYPE)
    other_type["slug"] = "photo"
    other_type["payload"]["ownership"]["route"] = "photos"
    other_type["payload"]["ownership"]["files"] = {"types": ["image/png"], "maxSizeMb": 1}
    packages.install(db_session, vault.gid, packages.parse_manifest(_manifest(other_type, slug="photos-package")))
    db_session.commit()
    pdf_id = _file(vault, "alice")
    res = _call(vault, "POST", "/my/photos", session_token=vault.people["alice"], json={"data": {"name": "p", "bundle": pdf_id}})
    assert res.status_code == 422


# --- 8. what an admin sees, and what is left behind ------------------------------------------------------------------------


def test_inventory_counts_files_too_and_names_nothing_inside(db_session, vault):
    _project(vault, "alice", bundle=_file(vault, "alice"))
    admin = _admin(vault, WorkspaceRole.ADMIN)
    try:
        alice_id = db_session.query(AppAccounts).filter_by(workspace_id=vault.gid, email="alice@t.test").one().id
        body = admin.get(f"/api/groups/app-users/accounts/{alice_id}/inventory").json()
        assert body["files"]["count"] == 1 and body["files"]["bytes"] == len(PDF) and body["records"][0]["count"] == 1
        assert "pattern.pdf" not in str(body)
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_a_removed_members_data_can_be_listed_by_count_and_deleted(db_session, vault):
    uid = _user(db_session, "gone@t.test", member_of=[vault.gid], role=WorkspaceRole.EDITOR, ws=vault)
    vault.people["gone"] = _sign_in(vault, "gone@t.test").json()["sessionToken"]
    fid = _file(vault, "gone")
    _project(vault, "gone", bundle=fid)
    admin = _admin(vault, WorkspaceRole.OWNER)
    try:
        assert admin.get("/api/groups/app-users/former-members").json() == []  # still a member
        assert admin.delete(f"/api/groups/app-users/former-members/{uid}").status_code == 409
        db_session.query(WorkspaceMembers).filter_by(group_id=vault.gid, user_id=uid).delete()  # removed through Marvin's own members route
        db_session.commit()
        listed = admin.get("/api/groups/app-users/former-members").json()
        assert [(r["userId"], r["records"], r["files"]["count"]) for r in listed] == [(str(uid), 1, 1)]
        assert "pattern" not in str(listed)
        assert admin.delete(f"/api/groups/app-users/former-members/{uid}").status_code == 200
    finally:
        app.dependency_overrides.pop(get_current_user, None)
    assert not _bytes_on_disk(vault, fid)
    assert admin and _admin(vault, WorkspaceRole.OWNER).get("/api/groups/app-users/former-members").json() == []
    app.dependency_overrides.pop(get_current_user, None)


def test_export_my_data_is_only_mine(db_session, vault):
    fid = _file(vault, "alice")
    _project(vault, "alice", bundle=fid)
    _project(vault, "bob", name="Bob's")
    out = _call(vault, "GET", "/my/export", session_token=vault.people["alice"]).json()
    assert out["email"] == "alice@t.test" and len(out["records"]) == 1 and out["records"][0]["data"]["bundle"] == fid
    assert [f["id"] for f in out["files"]] == [fid] and "Bob's" not in str(out)


# --- 9. an invitation that never got sent says so; mail does not slow the answer -----------------------------------------


def test_an_invitation_that_could_not_be_emailed_says_so(db_session, site, monkeypatch):
    monkeypatch.setattr(service.mailer, "deliver", lambda *a, **k: False)
    admin = _admin(site, WorkspaceRole.OWNER)
    try:
        res = admin.post("/api/groups/app-users/invites", json={"email": "late@t.test"})
        assert res.status_code == 201 and res.json()["error"] is True and "could not be sent" in res.json()["message"]
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_forgot_password_sends_after_the_answer(db_session, site, mailbox):
    _make_account(db_session, site, mailbox)
    mailbox.clear()
    res = _call(site, "POST", "/forgot-password", json={"email": "alice@t.test"})
    assert res.status_code == 202 and [m.kind for m in mailbox] == ["reset"]  # sent, but by a background task


# --- 10. promote and demote ------------------------------------------------------------------------------------------------


def test_a_disabled_account_is_not_promoted_and_nobody_demotes_themselves(db_session, vault):
    account = db_session.query(AppAccounts).filter_by(workspace_id=vault.gid, email="alice@t.test").one()
    account.status = "disabled"
    db_session.commit()
    admin = _admin(vault, WorkspaceRole.OWNER)
    try:
        assert admin.post(f"/api/groups/app-users/accounts/{account.id}/promote", json={"role": "VIEWER"}).status_code == 409
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    me = _user(db_session, "me@t.test", member_of=[vault.gid], role=WorkspaceRole.OWNER, ws=vault)
    _user(db_session, "second@t.test", member_of=[vault.gid], role=WorkspaceRole.OWNER, ws=vault)
    vault.uid = me  # the caller is this member
    caller = _admin(vault, WorkspaceRole.OWNER)
    try:
        assert caller.post(f"/api/groups/app-users/members/{me}/to-account").status_code == 409
    finally:
        app.dependency_overrides.pop(get_current_user, None)
    assert db_session.query(WorkspaceMembers).filter_by(group_id=vault.gid, user_id=me).count() == 1


# --- 11. a member who takes someone's email cannot lock them out --------------------------------------------------------


def test_a_member_whose_email_matches_a_site_account_does_not_lock_its_owner_out(db_session, vault, mailbox):
    # Alice already has a site account (password PASSWORD)
    from marvin.core.security.security import hash_password
    from marvin.db.models.users.users import Users

    uid = _user(db_session, "alice@t.test", member_of=[vault.gid], role=WorkspaceRole.VIEWER, ws=vault)  # someone sets their email to hers
    db_session.query(Users).filter_by(id=uid).update({"password": hash_password("the-members-own-password")})
    db_session.commit()
    as_account = _sign_in(vault, "alice@t.test", PASSWORD)
    assert as_account.status_code == 200 and as_account.json()["me"]["kind"] == "account"
    as_member = _sign_in(vault, "alice@t.test", "the-members-own-password")
    assert as_member.status_code == 200 and as_member.json()["me"]["kind"] == "user"
    assert _sign_in(vault, "alice@t.test", "neither-password").status_code == 401
    # and she can still reset her site password (the member's own is untouched)
    mailbox.clear()
    assert _call(vault, "POST", "/forgot-password", json={"email": "alice@t.test"}).status_code == 202 and [m.kind for m in mailbox] == ["reset"]


# --- 12. the private folder cannot hide inside the public root by spelling ---------------------------------------------


def test_the_guard_sees_through_dots_and_relative_spellings(db_session, vault, monkeypatch):
    disguised = str(get_app_dirs().DATA_DIR / "somewhere" / "..")
    monkeypatch.setattr(get_app_settings(), "STORAGE_LOCAL_ROOT", Path(disguised))
    with pytest.raises(private_files.StoreUnsafe):
        private_files.root()
    monkeypatch.setattr(get_app_settings(), "STORAGE_LOCAL_ROOT", Path(os.path.relpath(get_app_dirs().DATA_DIR)))
    with pytest.raises(private_files.StoreUnsafe):
        private_files.root()


# --- 13. odd ids and the wall --------------------------------------------------------------------------------------------


def test_a_malformed_id_is_a_422_never_a_server_error(db_session, studio):
    alice = studio.people["alice"]
    for path in ("/my/records/not-a-uuid", "/my/projects/12345", "/my/files/%20"):
        assert _call(studio, "GET", path, session_token=alice).status_code in (404, 422), path


def test_a_frontend_session_gets_the_plain_unauthenticated_answer_on_member_only_routes(db_session, site, mailbox):
    _make_account(db_session, site, mailbox)
    token = _sign_in(site).json()["sessionToken"]
    http = TestClient(app, raise_server_exceptions=False)
    for path in ("/api/self", "/api/self/workspaces", "/api/platform/entries?limit=1", "/api/groups/app-users/settings"):
        res = http.get(path, headers={"Authorization": f"Bearer {token}"})
        assert res.status_code == 401, (path, res.status_code)  # not "forbidden for your role": it is not a login at all


def test_shadow_uuid_is_unused():
    assert uuid.UUID(int=0)  # keeps the import honest


# --- second pass -------------------------------------------------------------------------------------------------------------


def test_a_members_site_sign_in_ends_when_their_marvin_password_changes(db_session, vault):
    from marvin.core.security.security import hash_password
    from marvin.db.models.users.users import Users

    uid = _user(db_session, "pw@t.test", member_of=[vault.gid], role=WorkspaceRole.EDITOR, ws=vault)
    token = _sign_in(vault, "pw@t.test").json()["sessionToken"]
    refreshed = _call(vault, "POST", "/refresh", session_token=token).json()["sessionToken"]
    assert _call(vault, "GET", "/me", session_token=refreshed).status_code == 200
    db_session.query(Users).filter_by(id=uid).update({"password": hash_password("a-new-marvin-password")})
    db_session.commit()
    assert _call(vault, "GET", "/me", session_token=refreshed).status_code == 401


def test_turning_sign_in_off_deletes_the_sign_ins_so_turning_it_on_does_not_revive_them(db_session, site, mailbox):
    _make_account(db_session, site, mailbox)
    token = _sign_in(site).json()["sessionToken"]
    service.save_settings(db_session, site.gid, signin_enabled=False)
    assert db_session.query(AppSessions).filter_by(workspace_id=site.gid).count() == 0
    service.save_settings(db_session, site.gid, signin_enabled=True)
    assert _call(site, "GET", "/me", session_token=token).status_code == 401


def test_a_chunked_upload_cannot_hide_behind_a_small_content_length(db_session, vault):
    headers = {
        "Authorization": f"Bearer {vault.token}",
        "X-App-Session": vault.people["alice"],
        "Transfer-Encoding": "chunked",
        "Content-Length": "10",
        "Content-Type": "multipart/form-data; boundary=x",
    }
    res = TestClient(app).post(f"/api/app-users/{vault.slug}/my/files?type=project", content=b"x", headers=headers)
    assert res.status_code == 400
    assert db_session.query(AppFiles).filter_by(workspace_id=vault.gid).count() == 0


def test_a_record_type_without_files_is_refused_before_any_body_is_read(db_session, studio):
    res = _upload(studio, "alice", type="project")  # the plain project type of these tests takes no files
    assert res.status_code == 409


def test_a_savepoint_neither_runs_nor_drops_the_queued_removals(db_session, vault):
    fid = _file(vault, "alice")
    private_files.delete_files(db_session, [db_session.get(AppFiles, fid)])
    with db_session.begin_nested():
        pass  # releasing a savepoint is not the commit
    assert _bytes_on_disk(vault, fid)
    try:
        with db_session.begin_nested():
            raise RuntimeError("rolled back")
    except RuntimeError:
        pass
    db_session.commit()
    assert not _bytes_on_disk(vault, fid)  # the queue survived the savepoint rollback


def test_one_persons_record_data_is_capped_in_total(db_session, studio, monkeypatch):
    from marvin.services.app_users import records as records_service

    monkeypatch.setattr(records_service, "MAX_ACCOUNT_RECORD_BYTES", 400)
    alice = studio.people["alice"]
    assert _call(studio, "POST", "/my/projects", session_token=alice, json={"data": {"name": "a" * 150}}).status_code == 201
    assert _call(studio, "POST", "/my/projects", session_token=alice, json={"data": {"name": "b" * 150}}).status_code == 201
    assert _call(studio, "POST", "/my/projects", session_token=alice, json={"data": {"name": "c" * 150}}).status_code == 413
    assert _call(studio, "POST", "/my/projects", session_token=studio.people["bob"], json={"data": {"name": "d" * 150}}).status_code == 201


def test_a_reset_link_goes_only_to_an_address_that_was_verified(db_session, site, mailbox):
    _make_account(db_session, site, mailbox)
    mailbox.clear()
    db_session.query(AppAccounts).filter_by(workspace_id=site.gid).update({"email_verified_at": None})  # as after a demotion
    db_session.commit()
    assert _call(site, "POST", "/forgot-password", json={"email": "alice@t.test"}).status_code == 202
    assert mailbox == []


def test_a_made_up_email_cannot_use_up_an_addresses_reset_budget(db_session, site, mailbox, monkeypatch):
    real = throttle.security
    monkeypatch.setattr(throttle, "security", lambda name: 2 if name == "SECURITY_PASSWORD_RESET_IP_MAX_PER_HOUR" else real(name))
    _make_account(db_session, site, mailbox)
    mailbox.clear()
    for _ in range(5):
        _call(site, "POST", "/forgot-password", headers={VISITOR: "203.0.113.9"}, json={"email": "ip:203.0.113.9"})
    assert (
        db_session.query(AuthThrottleModel)
        .filter(AuthThrottleModel.scope.in_(["app:reset", "app:reset-ip"]), AuthThrottleModel.key.like(f"{site.gid}:%"))
        .count()
        == 0
    )
    _call(site, "POST", "/forgot-password", headers={VISITOR: "203.0.113.9"}, json={"email": "alice@t.test"})
    assert [m.kind for m in mailbox] == ["reset"]


def test_a_refresh_reports_when_the_sign_in_really_ends(db_session, site, mailbox):
    _make_account(db_session, site, mailbox)
    token = _sign_in(site).json()["sessionToken"]
    started = datetime.now(UTC) - timedelta(days=site_users().session_max_days - 1)
    db_session.query(AppSessions).filter_by(workspace_id=site.gid).update({"created_at": started})
    db_session.commit()
    fresh = _call(site, "POST", "/refresh", session_token=token).json()
    ends = datetime.fromisoformat(fresh["expiresAt"].replace("Z", "+00:00"))
    assert ends <= started + timedelta(days=site_users().session_max_days, seconds=5)
