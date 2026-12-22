"""Site sign-in (``/api/app-users``): invitations, accounts, sessions, and the wall between a site's sign-in and Marvin's own API.

The things that must hold:
- opt-in: nothing works until the workspace turns sign-in on and the site's client holds ``app:signin``;
- the same email on two sites is two accounts; an invite never makes a second login for someone who is already a member;
- staff sign in with their own account, but only for a workspace they are a member of (a super admin with no membership cannot);
- every failure to sign in is the same answer, and site sign-in throttling never touches the admin's;
- a frontend session is refused by every route outside ``/api/app-users`` (including ``/api/self`` and MCP).
"""

import re
import uuid
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from pytest import fixture

from marvin.app import app
from marvin.core.dependencies import get_current_user
from marvin.core.permissions import Permissions
from marvin.core.security.security import hash_password
from marvin.db.models.app_users import AppAccounts, AppAccountTokens, AppInvites, AppSessions, AppWorkspaceSettings
from marvin.db.models.platform.auth_throttles import AuthThrottleModel
from marvin.db.models.users.roles import PlatformRole, WorkspaceRole
from marvin.db.models.users.users import Users
from marvin.db.models.users.workspace_members import WorkspaceMembers
from marvin.repos.all_repositories import get_repositories
from marvin.schemas.platform.api_clients import APIClientCreate
from marvin.services.app_users import service
from tests._workspaces import throwaway_workspace

PASSWORD = "correct-horse-battery"
SITE = "https://site.test"


@fixture
def mailbox(monkeypatch):
    """Every link the service would have emailed, instead of any SMTP."""
    sent: list[SimpleNamespace] = []
    monkeypatch.setattr(service.mailer, "deliver", lambda kind, to, link, name: sent.append(SimpleNamespace(kind=kind, to=to, link=link)) or True)
    return sent


def _token_in(link: str) -> str:
    return parse_qs(urlparse(link).query)["token"][0]


def _wipe(db, gid, user_ids=()):
    db.rollback()
    account_ids = [a.id for a in db.query(AppAccounts).filter(AppAccounts.workspace_id == gid)]
    db.query(AppSessions).filter(AppSessions.workspace_id == gid).delete(synchronize_session=False)
    if account_ids:
        db.query(AppAccountTokens).filter(AppAccountTokens.account_id.in_(account_ids)).delete(synchronize_session=False)
    db.query(AppInvites).filter(AppInvites.workspace_id == gid).delete(synchronize_session=False)
    db.query(AppAccounts).filter(AppAccounts.workspace_id == gid).delete(synchronize_session=False)
    db.query(AppWorkspaceSettings).filter(AppWorkspaceSettings.workspace_id == gid).delete(synchronize_session=False)
    db.query(AuthThrottleModel).filter(AuthThrottleModel.key.like(f"{gid}:%")).delete(synchronize_session=False)
    if user_ids:
        db.query(AppSessions).filter(AppSessions.user_id.in_(list(user_ids))).delete(synchronize_session=False)
        db.query(WorkspaceMembers).filter(WorkspaceMembers.user_id.in_(list(user_ids))).delete(synchronize_session=False)
        db.query(Users).filter(Users.id.in_(list(user_ids))).delete(synchronize_session=False)
    db.commit()


def _site(db, prefix: str, *, enabled: bool = True, allow: bool = True):
    """A workspace with its site client (holding `app:signin` unless `allow` is False) and sign-in switched on."""
    cm = throwaway_workspace(db, prefix)
    ws = cm.__enter__()
    perms = {Permissions.READ_PUBLISHED_ENTRIES: True, **({Permissions.APP_SIGNIN: True} if allow else {})}
    created = get_repositories(db, group_id=ws.gid).api_clients.create(APIClientCreate(name="site", permissions=perms))
    ws.token, ws.cm, ws.users = created.token, cm, []
    if enabled:
        service.save_settings(db, ws.gid, signin_enabled=True, site_url=SITE, site_url_given=True)
    return ws


def _close(db, ws):
    _wipe(db, ws.gid, ws.users)
    from marvin.db.models.platform.api_clients import APIClients

    db.query(APIClients).filter(APIClients.group_id == ws.gid).delete(synchronize_session=False)
    db.commit()
    ws.cm.__exit__(None, None, None)


@fixture
def site(db_session):
    ws = _site(db_session, "au")
    yield ws
    _close(db_session, ws)


@fixture
def other(db_session):
    ws = _site(db_session, "au2")
    yield ws
    _close(db_session, ws)


def _user(db, email, *, member_of=(), role=WorkspaceRole.VIEWER, platform_role=PlatformRole.NONE, ws=None):
    """A Marvin user with a real password and memberships. Registered on `ws` for cleanup."""
    uid = uuid.uuid4()
    db.add(
        Users(
            session=db,
            id=uid,
            username=f"u{uid.hex[:10]}",
            email=email,
            full_name="Staff Person",
            password=hash_password(PASSWORD),
            platform_role=platform_role,
            auth_method="MARVIN",
        )
    )
    db.flush()
    for gid in member_of:
        db.add(WorkspaceMembers(session=db, user_id=uid, group_id=gid, workspace_role=role))
    db.commit()
    if ws is not None:
        ws.users.append(uid)
    return uid


def _call(site, method, path, *, token=None, session_token=None, json=None, headers=None, client=None):
    h = {"Authorization": f"Bearer {token or site.token}", **(headers or {})}
    if session_token:
        h["X-App-Session"] = session_token
    return (client or TestClient(app)).request(method, f"/api/app-users/{site.slug}{path}", json=json, headers=h)


def _make_account(db, site, mailbox, email="alice@t.test", password=PASSWORD):
    service.invite(db, db.get(type(site.group), site.gid), email, None)
    token = _token_in(mailbox[-1].link)
    res = _call(site, "POST", "/accept-invite", json={"token": token, "password": password, "fullName": "Alice"})
    assert res.status_code == 201, res.text


def _sign_in(site, email="alice@t.test", password=PASSWORD):
    return _call(site, "POST", "/sign-in", json={"email": email, "password": password})


# --- opt-in --------------------------------------------------------------------------------------------------------------


def test_nothing_works_until_the_workspace_turns_sign_in_on(db_session):
    ws = _site(db_session, "auoff", enabled=False)
    try:
        assert _sign_in(ws).status_code == 403
        assert _call(ws, "POST", "/accept-invite", json={"token": "x", "password": PASSWORD}).status_code == 403
    finally:
        _close(db_session, ws)


def test_a_client_without_the_permission_is_refused(db_session):
    ws = _site(db_session, "auperm", allow=False)
    try:
        assert _sign_in(ws).status_code == 403
        assert "app:signin" in _sign_in(ws).text
    finally:
        _close(db_session, ws)


def test_a_clients_token_does_not_work_on_another_workspaces_slug(site, other):
    res = _call(other, "POST", "/sign-in", token=site.token, json={"email": "a@t.test", "password": PASSWORD})
    assert res.status_code == 403


def test_the_site_address_is_optional_and_must_look_like_one(db_session, site):
    from fastapi import HTTPException

    row = service.save_settings(db_session, site.gid, signin_enabled=True, site_url=None, site_url_given=True)
    assert row.signin_enabled is True and row.site_url is None  # Marvin's own sign-in pages work without one
    for bad in ("http://example.com", "https://user:pw@example.com", "https://example.com/path", "ftp://example.com"):
        with pytest.raises(HTTPException):
            service.clean_site_url(bad)


# --- accounts ------------------------------------------------------------------------------------------------------------


def test_invite_accept_sign_in_me_and_sign_out(db_session, site, mailbox):
    _make_account(db_session, site, mailbox)
    assert mailbox[0].kind == "invite" and mailbox[0].link.startswith(f"{SITE}/accept-invite?token=")

    res = _sign_in(site)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["sessionToken"].startswith("marvin_ap_")
    assert body["me"]["kind"] == "account" and body["me"]["email"] == "alice@t.test" and body["me"]["role"] is None

    mine = _call(site, "GET", "/me", session_token=body["sessionToken"])
    assert mine.status_code == 200 and mine.json()["email"] == "alice@t.test"
    assert _call(site, "GET", "/me").status_code == 401  # no session

    assert _call(site, "POST", "/sign-out", session_token=body["sessionToken"]).status_code == 200
    assert _call(site, "GET", "/me", session_token=body["sessionToken"]).status_code == 401


def test_the_session_token_is_only_stored_as_a_hash(db_session, site, mailbox):
    _make_account(db_session, site, mailbox)
    token = _sign_in(site).json()["sessionToken"]
    stored = [r.token_hash for r in db_session.query(AppSessions).filter(AppSessions.workspace_id == site.gid)]
    assert stored and token not in stored and all(len(h) == 64 for h in stored)


def test_refresh_gives_a_new_token_and_ends_the_old_one(db_session, site, mailbox):
    _make_account(db_session, site, mailbox)
    old = _sign_in(site).json()["sessionToken"]
    res = _call(site, "POST", "/refresh", session_token=old)
    assert res.status_code == 200
    new = res.json()["sessionToken"]
    assert new != old
    assert _call(site, "GET", "/me", session_token=old).status_code == 401
    assert _call(site, "GET", "/me", session_token=new).status_code == 200


def test_the_same_email_on_two_sites_is_two_unrelated_accounts(db_session, site, other, mailbox):
    _make_account(db_session, site, mailbox, password=PASSWORD)
    _make_account(db_session, other, mailbox, password="another-password-entirely")

    assert _sign_in(site).status_code == 200
    assert _sign_in(other, password="another-password-entirely").status_code == 200
    # the password of one site is not the other's
    assert _sign_in(other, password=PASSWORD).status_code == 401
    # a session from one site means nothing on the other, even with that site's own client token
    token = _sign_in(site).json()["sessionToken"]
    assert _call(other, "GET", "/me", session_token=token).status_code == 401


def test_a_site_has_no_accounts_until_invited(db_session, site):
    assert _sign_in(site, "nobody@t.test").status_code == 401


def test_an_invite_is_refused_for_someone_who_is_already_a_member(db_session, site, mailbox):
    _user(db_session, "staff@t.test", member_of=[site.gid], ws=site)
    with pytest.raises(Exception) as e:
        service.invite(db_session, db_session.get(type(site.group), site.gid), "STAFF@t.test", None)
    assert getattr(e.value, "status_code", None) == 409
    assert mailbox == []


def test_an_invite_is_refused_when_the_account_exists_and_works_once(db_session, site, mailbox):
    _make_account(db_session, site, mailbox)
    with pytest.raises(Exception) as e:
        service.invite(db_session, db_session.get(type(site.group), site.gid), "alice@t.test", None)
    assert getattr(e.value, "status_code", None) == 409
    reused = _call(site, "POST", "/accept-invite", json={"token": _token_in(mailbox[0].link), "password": PASSWORD})
    assert reused.status_code == 400


def test_an_expired_invite_and_a_short_password_are_refused(db_session, site, mailbox):
    from datetime import UTC, datetime, timedelta

    service.invite(db_session, db_session.get(type(site.group), site.gid), "late@t.test", None)
    token = _token_in(mailbox[-1].link)
    assert _call(site, "POST", "/accept-invite", json={"token": token, "password": "short"}).status_code == 422
    db_session.query(AppInvites).filter(AppInvites.workspace_id == site.gid).update({"expires_at": datetime.now(UTC) - timedelta(hours=1)})
    db_session.commit()
    assert _call(site, "POST", "/accept-invite", json={"token": token, "password": PASSWORD}).status_code == 400


# --- staff ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("role", [WorkspaceRole.VIEWER, WorkspaceRole.AUTHOR, WorkspaceRole.EDITOR, WorkspaceRole.ADMIN, WorkspaceRole.OWNER])
def test_every_role_of_the_workspace_signs_in_with_their_own_account(db_session, site, role):
    _user(db_session, f"{role.value.lower()}@t.test", member_of=[site.gid], role=role, ws=site)
    res = _sign_in(site, f"{role.value.lower()}@t.test")
    assert res.status_code == 200, res.text
    me = res.json()["me"]
    assert me["kind"] == "user" and me["role"] == role.value


def test_a_member_of_one_workspace_cannot_sign_in_to_anothers_site(db_session, site, other):
    _user(db_session, "owner@t.test", member_of=[site.gid], role=WorkspaceRole.OWNER, ws=site)
    assert _sign_in(site, "owner@t.test").status_code == 200
    assert _sign_in(other, "owner@t.test").status_code == 401


def test_a_super_admin_with_no_membership_cannot_sign_in(db_session, site):
    _user(db_session, "root@t.test", member_of=[], platform_role=PlatformRole.SUPER_ADMIN, ws=site)
    assert _sign_in(site, "root@t.test").status_code == 401


def test_a_super_admin_who_is_a_member_signs_in_like_anyone_else(db_session, site):
    _user(db_session, "root2@t.test", member_of=[site.gid], role=WorkspaceRole.OWNER, platform_role=PlatformRole.SUPER_ADMIN, ws=site)
    assert _sign_in(site, "root2@t.test").status_code == 200


def test_removing_a_membership_ends_the_session(db_session, site):
    uid = _user(db_session, "temp@t.test", member_of=[site.gid], role=WorkspaceRole.EDITOR, ws=site)
    token = _sign_in(site, "temp@t.test").json()["sessionToken"]
    assert _call(site, "GET", "/me", session_token=token).status_code == 200
    db_session.query(WorkspaceMembers).filter(WorkspaceMembers.user_id == uid).delete()
    db_session.commit()
    db_session.expire_all()
    assert _call(site, "GET", "/me", session_token=token).status_code == 401


# --- failures say nothing ------------------------------------------------------------------------------------------------


def test_every_failed_sign_in_is_the_same_answer(db_session, site, mailbox):
    _make_account(db_session, site, mailbox)
    _user(db_session, "staff@t.test", member_of=[site.gid], ws=site)
    wrong = [
        _sign_in(site, "alice@t.test", "not-the-password"),
        _sign_in(site, "ghost@t.test"),
        _sign_in(site, "staff@t.test", "not-the-password"),
    ]
    first = wrong[0]
    for res in wrong:
        assert res.status_code == 401 and res.json() == first.json()
    db_session.query(AppAccounts).filter(AppAccounts.workspace_id == site.gid).update({"status": "disabled"})
    db_session.commit()
    disabled = _sign_in(site)
    assert disabled.status_code == 401 and disabled.json() == first.json()


def test_repeated_failures_lock_the_site_sign_in_but_not_the_admin_one(db_session, site, mailbox):
    from marvin.services.platform_policy import security
    from marvin.services.security.login_throttle import ACCOUNT as ADMIN_ACCOUNT

    _make_account(db_session, site, mailbox)
    limit = security("SECURITY_MAX_LOGIN_ATTEMPTS")
    for _ in range(limit):
        assert _sign_in(site, "alice@t.test", "wrong-wrong-wrong").status_code == 401
    locked = _sign_in(site, "alice@t.test")  # even the right password now
    assert locked.status_code == 429 and "Retry-After" in locked.headers
    # the other site is untouched, and nothing was counted against the admin's sign-in
    assert (
        db_session.query(AuthThrottleModel).filter(AuthThrottleModel.scope == ADMIN_ACCOUNT, AuthThrottleModel.key.like(f"%{site.gid}%")).count() == 0
    )
    assert (
        db_session.query(AuthThrottleModel).filter(AuthThrottleModel.scope == "app:account", AuthThrottleModel.key.like(f"{site.gid}:%")).count() == 1
    )


# --- password reset ------------------------------------------------------------------------------------------------------


def test_forgot_and_reset_password(db_session, site, mailbox):
    _make_account(db_session, site, mailbox)
    old_session = _sign_in(site).json()["sessionToken"]
    mailbox.clear()

    known = _call(site, "POST", "/forgot-password", json={"email": "alice@t.test"})
    unknown = _call(site, "POST", "/forgot-password", json={"email": "ghost@t.test"})
    assert known.status_code == unknown.status_code == 202 and known.json() == unknown.json()
    assert [m.kind for m in mailbox] == ["reset"] and mailbox[0].to == "alice@t.test"

    token = _token_in(mailbox[0].link)
    assert _call(site, "POST", "/reset-password", json={"token": token, "password": "a-brand-new-password"}).status_code == 200
    assert _sign_in(site, password=PASSWORD).status_code == 401
    assert _sign_in(site, password="a-brand-new-password").status_code == 200
    assert _call(site, "GET", "/me", session_token=old_session).status_code == 401  # every earlier sign-in ended
    assert _call(site, "POST", "/reset-password", json={"token": token, "password": "yet-another-password"}).status_code == 400  # once


def test_a_staff_member_gets_no_reset_email_from_the_site(db_session, site, mailbox):
    _user(db_session, "staff@t.test", member_of=[site.gid], ws=site)
    assert _call(site, "POST", "/forgot-password", json={"email": "staff@t.test"}).status_code == 202
    assert mailbox == []


# --- the wall ------------------------------------------------------------------------------------------------------------


# Not walked: this feature's own routes, and the sign-in form, which answers a missing password with 401 by design (and
# would count failed attempts against the admin's throttle).
_SKIP = ("/api/app-users", "/api/auth/token")


def _route_samples():
    """Every concrete route of the app outside /api/app-users, with placeholders filled in. Read from the OpenAPI table (this
    FastAPI keeps included routers nested, so `app.routes` does not list them), plus the MCP routes it leaves out."""
    seen = set()
    for path, operations in app.openapi()["paths"].items():
        for method in operations:
            method = method.upper()
            if method in ("HEAD", "OPTIONS") or path.startswith(_SKIP) or (method, path) in seen:
                continue
            seen.add((method, path))
            yield method, re.sub(r"\{[^}]+\}", str(uuid.uuid4()), path)
    for path in ("/mcp", f"/mcp/w/{uuid.uuid4()}"):
        for method in ("GET", "POST", "DELETE"):
            yield method, path


def test_a_frontend_session_is_refused_everywhere_outside_the_app_users_routes(db_session, site, mailbox):
    """Anything that refuses a caller with no credentials must refuse a frontend session just as hard, wherever the token is
    offered. Covers /api/self, /api/platform, /api/publish, /api/admin and MCP."""
    _make_account(db_session, site, mailbox)
    from marvin.core.security.security import create_access_token

    owner = _user(db_session, "owner@t.test", member_of=[site.gid], role=WorkspaceRole.OWNER, ws=site)
    tokens = [_sign_in(site).json()["sessionToken"], _sign_in(site, "owner@t.test").json()["sessionToken"]]
    http = TestClient(app, raise_server_exceptions=False)
    # Control: the same Owner's real Marvin login does get through, so the refusals below are the token's doing.
    own_login = {"Authorization": f"Bearer {create_access_token({'sub': str(owner)})}"}
    assert http.get("/api/self", headers=own_login).status_code == 200
    checked = 0
    for method, path in _route_samples():
        body = {} if method in ("POST", "PUT", "PATCH") else None
        anonymous = http.request(method, path, json=body)
        if anonymous.status_code not in (401, 403):
            continue  # a public route: nothing to protect
        for token in tokens:
            for headers in ({"Authorization": f"Bearer {token}"}, {"X-App-Session": token}, {"Cookie": f"marvin.access_token={token}"}):
                res = http.request(method, path, json=body, headers=headers)
                assert res.status_code in (401, 403), f"{method} {path} gave {res.status_code} to a frontend session via {list(headers)[0]}"
        checked += 1
    assert checked > 100  # the table really was walked


def test_the_app_session_is_not_accepted_as_a_client_or_the_other_way_round(db_session, site, mailbox):
    _make_account(db_session, site, mailbox)
    token = _sign_in(site).json()["sessionToken"]
    # a session in place of the site's client token
    assert _call(site, "GET", "/me", token=token, session_token=token).status_code == 401
    # a client token in place of a session
    assert _call(site, "GET", "/me", session_token=site.token).status_code == 401
    # a session is no good on the publishing API
    pub = TestClient(app).get(f"/api/publish/{site.slug}/entries", headers={"Authorization": f"Bearer {token}"})
    assert pub.status_code == 401


def test_a_marvin_login_token_is_not_a_site_session(db_session, site):
    from marvin.core.security.security import create_access_token

    uid = _user(db_session, "jwt@t.test", member_of=[site.gid], role=WorkspaceRole.OWNER, ws=site)
    jwt = create_access_token({"sub": str(uid)})
    assert _call(site, "GET", "/me", session_token=jwt).status_code == 401


# --- the admin side ------------------------------------------------------------------------------------------------------


def _admin(site, role):
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=site.uid,
        group_id=site.gid,
        active_group_id=site.gid,
        admin=False,
        is_superuser=False,
        full_name="Admin",
        platform_role=PlatformRole.NONE,
        workspace_memberships=[],
        get_workspace_role=lambda group_id: role if str(group_id) == str(site.gid) else None,
    )
    return TestClient(app)


def test_an_admin_manages_sign_in_and_cannot_read_anything_but_the_account_list(db_session, mailbox):
    ws = _site(db_session, "auadm", enabled=False)
    try:
        admin = _admin(ws, WorkspaceRole.ADMIN)
        base = "/api/groups/app-users"
        assert admin.get(f"{base}/settings").json()["signinEnabled"] is False
        on = admin.put(f"{base}/settings", json={"signinEnabled": True})
        assert on.status_code == 200 and on.json()["siteUrl"] is None  # no site address needed: Marvin's own pages work
        saved = admin.put(f"{base}/settings", json={"signinEnabled": True, "siteUrl": SITE})
        assert saved.status_code == 200 and saved.json()["siteUrl"] == SITE

        assert admin.post(f"{base}/invites", json={"email": "bob@t.test"}).status_code == 201
        assert mailbox[-1].to == "bob@t.test"
        accepted = _call(ws, "POST", "/accept-invite", json={"token": _token_in(mailbox[-1].link), "password": PASSWORD})
        assert accepted.status_code == 201

        listed = admin.get(f"{base}/accounts").json()
        assert [a["email"] for a in listed] == ["bob@t.test"]
        assert "passwordHash" not in listed[0] and "password" not in str(listed[0]).lower()

        session = _call(ws, "POST", "/sign-in", json={"email": "bob@t.test", "password": PASSWORD}).json()["sessionToken"]
        off = admin.patch(f"{base}/accounts/{listed[0]['id']}", json={"status": "disabled"})
        assert off.status_code == 200 and off.json()["status"] == "disabled"
        assert _call(ws, "GET", "/me", session_token=session).status_code == 401  # signed out at once
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        _close(db_session, ws)


@pytest.mark.parametrize("role", [WorkspaceRole.VIEWER, WorkspaceRole.AUTHOR, WorkspaceRole.EDITOR])
def test_only_admins_and_owners_manage_site_sign_in(db_session, role):
    ws = _site(db_session, "auroles")
    try:
        client = _admin(ws, role)
        for method, path, body in (
            ("GET", "/settings", None),
            ("PUT", "/settings", {"signinEnabled": False}),
            ("POST", "/invites", {"email": "x@t.test"}),
            ("GET", "/accounts", None),
        ):
            assert client.request(method, f"/api/groups/app-users{path}", json=body).status_code == 403, (method, path)
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        _close(db_session, ws)
