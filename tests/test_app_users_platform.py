# ruff: noqa: F811
"""Site users in Admin > Site settings (Marvin-wide): the master switch (off in a fresh Marvin; off means a workspace is not even offered the
switch and nothing of it runs), the hosted pages' switch, the lifetimes, and the ceilings on what a person may keep."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from marvin.app import app
from marvin.core.config import get_app_settings
from marvin.core.dependencies import get_current_user
from marvin.db.models.users.roles import PlatformRole, WorkspaceRole
from marvin.services import platform_policy as pp
from marvin.services.app_users import service
from tests.test_app_files import _project, vault  # noqa: F401
from tests.test_app_users import PASSWORD, SITE, _admin, _call, _make_account, _sign_in, mailbox, site  # noqa: F401
from tests.test_app_users_hosted import _hosted, _hosted_account

POLICY = "/api/admin/platform-policy/site-users"


@pytest.fixture(autouse=True)
def _fresh_policy(db_session):
    from marvin.services.platform_settings import PlatformSettingsService

    svc = PlatformSettingsService(db_session)
    saved = svc.get(pp.SITE_USERS_KEY)
    svc.set(pp.SITE_USERS_KEY, {})
    pp.clear_cache()
    yield
    svc.set(pp.SITE_USERS_KEY, saved or {})
    pp.clear_cache()


@pytest.fixture
def platform_admin():
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id="00000000-0000-0000-0000-00000000a0a0",
        group_id=None,
        admin=True,
        is_superuser=True,
        username="platform-admin",
        full_name="Platform Admin",
        platform_role=PlatformRole.SUPER_ADMIN,
    )
    yield TestClient(app)
    app.dependency_overrides.pop(get_current_user, None)


def _platform(db, **values):
    pp.save_site_users(db, values)


# ── the master switch ────────────────────────────────────────────────────────


def test_a_fresh_marvin_has_site_sign_in_off(monkeypatch):
    monkeypatch.setattr(get_app_settings(), "SITE_USERS_ENABLED", False)
    pp.clear_cache()
    policy = pp.site_users()
    assert policy.enabled is False and policy.hosted_pages is True
    assert (policy.session_hours, policy.session_max_days, policy.invite_hours, policy.handoff_seconds) == (168, 30, 168, 60)


def test_with_it_off_a_workspace_cannot_turn_sign_in_on_and_is_told_why(db_session, site, monkeypatch):
    service.save_settings(db_session, site.gid, signin_enabled=False)
    monkeypatch.setattr(get_app_settings(), "SITE_USERS_ENABLED", False)
    pp.clear_cache()
    admin = _admin(site, WorkspaceRole.OWNER)
    try:
        read = admin.get("/api/groups/app-users/settings").json()
        assert read["platformEnabled"] is False and read["signinEnabled"] is False
        assert admin.get("/api/groups/app-users/overview").json()["platformEnabled"] is False
        refused = admin.put("/api/groups/app-users/settings", json={"signinEnabled": True})
        assert refused.status_code == 409 and "Admin" in refused.json()["detail"]
        assert admin.get("/api/groups/app-users/settings").json()["signinEnabled"] is False  # nothing was saved
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_turned_off_after_the_fact_nothing_runs_and_nothing_is_lost(db_session, site, mailbox, monkeypatch):
    _hosted_account(db_session, site, mailbox)
    token = _sign_in(site).json()["sessionToken"]
    hosted = _hosted(site, "POST", "/sign-in", json={"email": "alice@t.test", "password": PASSWORD}).json()["sessionToken"]
    monkeypatch.setattr(get_app_settings(), "SITE_USERS_ENABLED", False)
    pp.clear_cache()

    assert _call(site, "GET", "/me", session_token=token).status_code == 401  # signed-in people are out while it is off
    assert _sign_in(site).status_code == 403
    assert _hosted(site, "GET", "/about").status_code == 404 and _hosted(site, "GET", "/me", session_token=hosted).status_code == 404
    admin = _admin(site, WorkspaceRole.OWNER)
    try:
        assert admin.get("/api/groups/app-users/settings").json()["signinEnabled"] is True  # the workspace's own choice is untouched
        assert admin.get("/api/groups/app-users/people").status_code == 200  # and its people are still there to see
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    monkeypatch.setattr(get_app_settings(), "SITE_USERS_ENABLED", True)
    pp.clear_cache()
    assert _call(site, "GET", "/me", session_token=token).status_code == 200  # allowed again: back as it was


def test_the_hosted_pages_have_their_own_switch_and_a_sites_own_server_is_not_affected(db_session, site, mailbox):
    _hosted_account(db_session, site, mailbox)
    _platform(db_session, hosted_pages=False)
    assert _hosted(site, "GET", "/about").status_code == 404
    assert _sign_in(site).status_code == 200  # the site's own server, with its API client, still signs people in
    _platform(db_session, hosted_pages=None)
    assert _hosted(site, "GET", "/about").status_code == 200


# ── the admin settings ───────────────────────────────────────────────────────


def test_the_admin_api_reads_and_saves_the_policy(db_session, platform_admin):
    body = platform_admin.get(POLICY).json()
    assert body["hostedPages"] is True and body["hostedPagesDefault"] is True
    assert [f["key"] for f in body["fields"]][:4] == [
        "SITE_USERS_SESSION_HOURS",
        "SITE_USERS_SESSION_MAX_DAYS",
        "SITE_USERS_INVITE_HOURS",
        "SITE_USERS_HANDOFF_SECONDS",
    ]
    saved = platform_admin.put(POLICY, json={"enabled": False, "hostedPages": False, "values": {"SITE_USERS_INVITE_HOURS": 24}})
    assert saved.status_code == 200, saved.text
    assert saved.json()["hostedPages"] is False
    assert pp.site_users().invite_hours == 24 and pp.site_users().hosted_pages is False
    cleared = platform_admin.put(POLICY, json={"hostedPages": None, "values": {"SITE_USERS_INVITE_HOURS": None}}).json()
    assert cleared["hostedPages"] is True and pp.site_users().invite_hours == 168
    # a switch not sent is left as it was
    platform_admin.put(POLICY, json={"enabled": True})
    platform_admin.put(POLICY, json={"values": {"SITE_USERS_INVITE_HOURS": 48}})
    assert pp.site_users().enabled is True


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"SITE_USERS_HANDOFF_SECONDS": 5}, "between 10 and 600"),
        ({"SITE_USERS_SESSION_HOURS": 0}, "between 1"),
        ({"SITE_USERS_MAX_FILE_MB": "many"}, "whole number"),
        ({"SITE_USERS_SESSION_HOURS": 24 * 90, "SITE_USERS_SESSION_MAX_DAYS": 1}, "can't be longer"),
        ({"SECURITY_PASSWORD_MIN_LENGTH": 8}, "not a site users setting"),
    ],
)
def test_bad_values_are_refused(db_session, values, message):
    with pytest.raises(pp.PolicyError, match=message):
        pp.save_site_users(db_session, values)


def test_the_admin_api_is_for_super_admins_only(db_session):
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id="00000000-0000-0000-0000-00000000b0b0",
        group_id=None,
        admin=True,
        is_superuser=False,
        username="ws-admin",
        full_name="Workspace Admin",
        platform_role=PlatformRole.NONE,
    )
    try:
        c = TestClient(app)
        assert c.get(POLICY).status_code == 403 and c.put(POLICY, json={"enabled": True}).status_code == 403
    finally:
        app.dependency_overrides.pop(get_current_user, None)


# ── what the settings change ─────────────────────────────────────────────────


def test_the_lifetimes_are_the_ones_set(db_session, site, mailbox):
    _platform(db_session, SITE_USERS_SESSION_HOURS=2, SITE_USERS_INVITE_HOURS=3)
    _make_account(db_session, site, mailbox)
    signed = _sign_in(site).json()
    assert abs(datetime.fromisoformat(signed["expiresAt"]) - (datetime.now(UTC) + timedelta(hours=2))) < timedelta(minutes=2)
    group = db_session.get(type(site.group), site.gid)
    service.invite(db_session, group, "later@t.test", None)
    from marvin.db.models.app_users import AppInvites

    invite = db_session.query(AppInvites).filter_by(workspace_id=site.gid, email="later@t.test").one()
    assert abs(invite.expires_at - (datetime.now(UTC) + timedelta(hours=3))) < timedelta(minutes=2)


def test_a_package_cannot_ask_for_more_than_marvin_allows(db_session, vault):
    assert _project(vault, "alice").status_code == 201
    assert _project(vault, "alice").status_code == 201  # the package allows plenty
    _platform(db_session, SITE_USERS_MAX_RECORDS_PER_TYPE=2)
    third = _project(vault, "alice")
    assert third.status_code == 409 and "limit of 2" in third.json()["detail"]


def test_lowering_the_file_ceiling_does_not_break_saving_a_record_that_already_has_a_larger_file(db_session, vault):
    from marvin.db.models.app_users import AppFiles
    from tests.test_app_files import _file

    fid = _file(vault, "alice")
    made = _project(vault, "alice", bundle=fid)
    assert made.status_code == 201, made.text
    db_session.query(AppFiles).filter_by(id=fid).one().size_bytes = 5 * 1024 * 1024
    db_session.commit()
    _platform(db_session, SITE_USERS_MAX_FILE_MB=1)
    record_id = made.json()["id"]
    renamed = _call(
        vault, "PATCH", f"/my/records/{record_id}", session_token=vault.people["alice"], json={"data": {"name": "Renamed", "bundle": fid}}
    )
    assert renamed.status_code == 200, renamed.text  # the file was already there: only a file being added has to fit the ceiling now
