"""Remote MCP slice 2: the OAuth authorization server, consent and connected apps (tasks/mcp-oauth-plan.md §6.2).

Driven through the real app with a real user and a signed-in session (a JWT), the way claude.ai or Claude Code would:
register → authorize → consent → code → token → /mcp → refresh → revoke.
"""

from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest

from marvin.core.security import create_access_token
from marvin.db.models.users.roles import WorkspaceRole
from marvin.services import platform_policy
from marvin.services.mcp_remote import limits
from marvin.services.mcp_remote import oauth as svc
from tests import _remote_mcp_oauth
from tests._remote_mcp_oauth import (
    ISSUER,
    REDIRECT,
    _authorize,
    _basic,
    _code,
    _connect,
    _consent,
    _mcp,
    _open_session,
    _pkce,
    _ref,
    _register,
    _rpc_body,
)

client = _remote_mcp_oauth.client
on = _remote_mcp_oauth.on
ws = _remote_mcp_oauth.ws


# ── the whole flow ───────────────────────────────────────────────────────────


def test_a_client_signs_in_reaches_mcp_refreshes_and_is_revoked(client, on, ws, db_session):
    from marvin.services.event_bus_service.event_types import EventTypes

    owner = ws()
    reg, tokens = _connect(client, owner)
    assert tokens["access_token"].startswith("marvin_at_") and tokens["refresh_token"].startswith("marvin_rt_")
    assert tokens["scope"] == "marvin:read" and tokens["expires_in"] == 3600

    session = _open_session(client, tokens["access_token"])
    tools = _rpc_body(_mcp(client, tokens["access_token"], "tools/list", session=session, rpc_id=2))["result"]["tools"]
    assert tools and all(t["annotations"]["readOnlyHint"] for t in tools)  # a read-only connection

    fresh = client.post("/oauth/token", data={"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"]}, headers=_basic(reg))
    assert fresh.status_code == 200 and fresh.json()["refresh_token"] != tokens["refresh_token"]

    apps = client.get("/api/users/self/connected-apps", headers={"Authorization": f"Bearer {owner.jwt}"}).json()
    assert [(a["clientName"], a["redirectHost"], a["access"]) for a in apps] == [("Test Claude", "127.0.0.1:53682", "read")]
    assert client.post(f"/api/users/self/connected-apps/{apps[0]['id']}/revoke", headers={"Authorization": f"Bearer {owner.jwt}"}).status_code == 200
    assert _mcp(client, fresh.json()["access_token"]).status_code == 401

    kinds = [e["event_type"] for e in on.events]
    assert kinds == [EventTypes.mcp_connection_authorized, EventTypes.mcp_connection_revoked]
    payload = on.events[0]["document_data"].model_dump_json()
    assert "marvin_at_" not in payload and "marvin_rt_" not in payload and reg["client_secret"] not in payload


def test_mcp_without_a_good_token_points_at_the_metadata(client, on):
    res = _mcp(client, None)
    assert res.status_code == 401
    assert res.headers["www-authenticate"] == f'Bearer resource_metadata="{ISSUER}/.well-known/oauth-protected-resource/mcp"'
    bad = _mcp(client, "marvin_at_not-a-token")
    assert bad.status_code == 401 and 'error="invalid_token"' in bad.headers["www-authenticate"]
    assert _mcp(client, "marvin_tk_a-personal-token").status_code == 401  # personal tokens don't work here


def test_everything_is_404_while_the_switch_is_off(client, monkeypatch):
    off = platform_policy.RemoteMcpPolicy(False, 60, 30, 180, (), True)
    monkeypatch.setattr(platform_policy, "remote_mcp", lambda: off)
    assert client.post("/oauth/register", json={}).status_code == 404
    assert client.get("/oauth/authorize").status_code == 404
    assert client.post("/oauth/token").status_code == 404
    assert client.post("/mcp", json={}).status_code == 404
    assert client.get("/api/oauth/requests/x").status_code in (401, 404)


# ── registration and authorize ───────────────────────────────────────────────


@pytest.mark.parametrize(
    "uri, ok",
    [
        ("https://claude.ai/api/mcp/auth_callback", True),
        ("http://localhost:33418/callback", True),
        ("http://[::1]:9/x", True),
        ("https://evil.example/cb", False),
        ("http://claude.ai/api/mcp/auth_callback", False),
    ],
)
def test_only_allowed_redirect_uris_register(client, on, uri, ok):
    res = client.post("/oauth/register", json={"client_name": "Test X", "redirect_uris": [uri]})
    assert (res.status_code == 201) is ok, res.text
    if ok:
        assert "client_secret" in res.json()


def test_an_unknown_client_or_redirect_gets_a_page_never_a_redirect(client, on):
    _verifier, challenge = _pkce()
    res = client.get("/oauth/authorize", params={"client_id": "marvin_oc_nope", "redirect_uri": "https://evil.example/cb", "response_type": "code"})
    assert res.status_code == 400 and "location" not in res.headers and "Can't connect" in res.text
    reg = _register(client)
    res = _authorize(client, reg, challenge, redirect_uri="http://127.0.0.1:1/other")
    assert res.status_code == 400 and "location" not in res.headers


@pytest.mark.parametrize(
    "params, error",
    [
        ({"code_challenge_method": "plain"}, "invalid_request"),
        ({"code_challenge": None}, "invalid_request"),
        ({"resource": "https://elsewhere.example/mcp"}, "invalid_target"),
        ({"scope": "admin"}, "invalid_scope"),
    ],
)
def test_bad_requests_go_back_to_the_client_with_the_error(client, on, params, error):
    _verifier, challenge = _pkce()
    res = _authorize(client, _register(client), challenge, **params)
    assert res.status_code == 302
    q = parse_qs(urlsplit(res.headers["location"]).query)
    assert q["error"] == [error] and q["state"] == ["s-1"] and res.headers["location"].startswith(REDIRECT)


def test_authorize_sets_no_cookie(client, on):
    _verifier, challenge = _pkce()
    res = _authorize(client, _register(client), challenge)
    assert res.status_code == 302 and "set-cookie" not in res.headers


# ── consent ──────────────────────────────────────────────────────────────────


def test_consent_needs_a_session_not_a_personal_token(client, on, ws):
    _verifier, challenge = _pkce()
    ref = _ref(_authorize(client, _register(client), challenge))
    assert client.get(f"/api/oauth/requests/{ref}", headers={"Authorization": "Bearer marvin_tk_something"}).status_code == 403
    long_jwt = create_access_token({"sub": str(ws().uid), "long_token": True, "id": 1})
    assert client.get(f"/api/oauth/requests/{ref}", headers={"Authorization": f"Bearer {long_jwt}"}).status_code == 403


def test_consent_refuses_other_workspaces_low_roles_wrong_nonces_and_old_requests(client, on, ws, db_session):
    from marvin.db.models.platform.oauth import OAuthAuthorizationRequestModel

    viewer, stranger = ws("Viewer", WorkspaceRole.VIEWER), ws("Other")
    reg = _register(client)

    def fresh_ref():
        return _ref(_authorize(client, reg, _pkce()[1]))

    assert _consent(client, fresh_ref(), viewer, workspace=stranger.gid).status_code == 403  # not a member
    assert _consent(client, fresh_ref(), viewer, access="write").status_code == 403  # write needs EDITOR
    assert _consent(client, fresh_ref(), viewer, nonce="forged").status_code == 403
    ref = fresh_ref()
    db_session.query(OAuthAuthorizationRequestModel).filter_by(ref_lookup=svc._hash(ref)).update({"expires_at": svc._now() - timedelta(minutes=1)})
    db_session.commit()
    auth = {"Authorization": f"Bearer {viewer.jwt}"}
    assert (
        client.post(f"/api/oauth/requests/{ref}/approve", json={"consentNonce": "x", "workspaceId": str(viewer.gid)}, headers=auth).status_code == 410
    )
    assert _code(_consent(client, fresh_ref(), viewer))  # read-only works for a viewer


def test_deny_sends_access_denied_and_a_second_approve_is_harmless(client, on, ws):
    owner = ws()
    reg = _register(client)
    denied = _consent(client, _ref(_authorize(client, reg, _pkce()[1])), owner, decision="deny")
    q = parse_qs(urlsplit(denied.json()["redirectTo"]).query)
    assert q["error"] == ["access_denied"] and q["state"] == ["s-1"]

    ref = _ref(_authorize(client, reg, _pkce()[1]))
    auth = {"Authorization": f"Bearer {owner.jwt}"}
    nonce = client.get(f"/api/oauth/requests/{ref}", headers=auth).json()["consentNonce"]
    body = {"consentNonce": nonce, "workspaceId": str(owner.gid), "access": "read"}
    assert client.post(f"/api/oauth/requests/{ref}/approve", json=body, headers=auth).json()["redirectTo"]
    again = client.post(f"/api/oauth/requests/{ref}/approve", json=body, headers=auth).json()
    assert again == {"redirectTo": None, "already": True}


def test_a_workspace_that_turned_off_mcp_can_not_be_chosen(client, on, ws, db_session):
    from marvin.db.models.groups.ai_settings import WorkspaceAISettingsModel

    owner = ws()
    db_session.add(WorkspaceAISettingsModel(session=db_session, group_id=owner.gid, invocation_sources={"mcp": False}))
    db_session.commit()
    try:
        res = _consent(client, _ref(_authorize(client, _register(client), _pkce()[1])), owner)
        assert res.status_code == 403 and "external MCP hosts" in res.json()["detail"]
    finally:
        db_session.query(WorkspaceAISettingsModel).filter_by(group_id=owner.gid).delete()
        db_session.commit()


# ── tokens ───────────────────────────────────────────────────────────────────


def test_a_code_works_once_and_a_second_use_revokes_what_it_issued(client, on, ws):
    owner = ws()
    reg = _register(client)
    verifier, challenge = _pkce()
    code = _code(_consent(client, _ref(_authorize(client, reg, challenge)), owner))
    form = {"grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT, "code_verifier": verifier}
    first = client.post("/oauth/token", data=form, headers=_basic(reg))
    assert first.status_code == 200
    second = client.post("/oauth/token", data=form, headers=_basic(reg))
    assert second.status_code == 400 and second.json()["error"] == "invalid_grant"
    assert _mcp(client, first.json()["access_token"]).status_code == 401


def test_pkce_secret_and_redirect_must_all_match(client, on, ws):
    owner = ws()
    reg = _register(client)
    verifier, challenge = _pkce()
    code = _code(_consent(client, _ref(_authorize(client, reg, challenge)), owner))
    base = {"grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT, "code_verifier": verifier}
    assert client.post("/oauth/token", data={**base, "code_verifier": "wrong" * 10}, headers=_basic(reg)).json()["error"] == "invalid_grant"
    wrong_secret = client.post("/oauth/token", data=base, headers=_basic({**reg, "client_secret": "marvin_cs_wrong"}))
    assert wrong_secret.status_code == 401 and wrong_secret.headers["www-authenticate"].startswith("Basic")
    assert client.post("/oauth/token", data={**base, "redirect_uri": "http://127.0.0.1:9/x"}, headers=_basic(reg)).json()["error"] == "invalid_grant"
    posted = client.post("/oauth/token", data={**base, "client_id": reg["client_id"], "client_secret": reg["client_secret"]})
    assert posted.status_code == 200  # client_secret_post works too


def test_a_public_client_signs_in_with_pkce_alone(client, on, ws):
    reg = _register(client, token_endpoint_auth_method="none")
    assert "client_secret" not in reg
    verifier, challenge = _pkce()
    code = _code(_consent(client, _ref(_authorize(client, reg, challenge)), ws()))
    res = client.post(
        "/oauth/token",
        data={"grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT, "code_verifier": verifier, "client_id": reg["client_id"]},
    )
    assert res.status_code == 200, res.text


def test_a_reused_refresh_token_inside_the_grace_is_refused_after_it_revokes_the_grant(client, on, ws, db_session):
    from marvin.db.models.platform.oauth import OAuthTokenModel
    from marvin.services.event_bus_service.event_types import EventTypes

    reg, tokens = _connect(client, ws())
    form = {"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"]}
    rotated = client.post("/oauth/token", data=form, headers=_basic(reg)).json()

    retry = client.post("/oauth/token", data=form, headers=_basic(reg))
    assert retry.json()["error"] == "invalid_grant" and _mcp(client, rotated["access_token"]).status_code == 200  # a retry race

    db_session.query(OAuthTokenModel).filter_by(token_lookup=svc._hash(tokens["refresh_token"])).update(
        {"rotated_at": svc._now() - timedelta(seconds=svc.REUSE_GRACE_SECONDS + 5)}
    )
    db_session.commit()
    stolen = client.post("/oauth/token", data=form, headers=_basic(reg))
    assert stolen.json()["error"] == "invalid_grant" and _mcp(client, rotated["access_token"]).status_code == 401
    assert EventTypes.mcp_token_reuse_detected in [e["event_type"] for e in on.events]


def test_a_refresh_can_not_widen_the_scope_and_revoke_ends_the_grant(client, on, ws):
    reg, tokens = _connect(client, ws())
    wider = client.post("/oauth/token", data={"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"], "scope": "marvin:write"},
                        headers=_basic(reg))  # fmt: skip
    assert wider.json()["error"] == "invalid_scope"
    assert client.post("/oauth/revoke", data={"token": tokens["refresh_token"]}, headers=_basic(reg)).status_code == 200
    assert _mcp(client, tokens["access_token"]).status_code == 401


def test_losing_the_membership_disconnects_the_app(client, on, ws, db_session):
    from marvin.db.models.users.workspace_members import WorkspaceMembers
    from marvin.services.event_bus_service.event_types import EventTypes

    owner = ws()
    _reg, tokens = _connect(client, owner)
    db_session.query(WorkspaceMembers).filter_by(user_id=owner.uid).delete()
    db_session.commit()
    assert _mcp(client, tokens["access_token"]).status_code == 401
    revoked = [e for e in on.events if e["event_type"] == EventTypes.mcp_connection_revoked]
    assert revoked and revoked[0]["document_data"].reason == "membership_lost"


def test_write_needs_an_editor_and_shows_on_the_grant(client, on, ws):
    editor = ws("Editor", WorkspaceRole.EDITOR)
    _reg, tokens = _connect(client, editor, access="write")
    assert tokens["scope"] == "marvin:read marvin:write"


def test_super_admins_list_and_revoke_any_connected_app(client, on, ws, db_session):
    from marvin.db.models.users import Users

    owner, admin = ws(), ws("Admin")
    db_session.query(Users).filter_by(id=admin.uid).update({"platform_role": "SUPER_ADMIN", "is_superuser": True})
    db_session.commit()
    _reg, tokens = _connect(client, owner)
    assert client.get("/api/admin/connected-apps", headers={"Authorization": f"Bearer {owner.jwt}"}).status_code == 403
    rows = client.get("/api/admin/connected-apps", headers={"Authorization": f"Bearer {admin.jwt}"}).json()
    mine = next(r for r in rows if r["userId"] == str(owner.uid))
    assert (
        client.post(f"/api/admin/connected-apps/{mine['id']}/revoke", headers={"Authorization": f"Bearer {admin.jwt}"}).json()["revokedReason"]
        == "admin"
    )
    assert _mcp(client, tokens["access_token"]).status_code == 401


def test_registration_is_rate_limited(client, on):
    for _ in range(limits.LIMITS["register"][0]):
        _register(client)
    res = client.post("/oauth/register", json={"client_name": "Test Y", "redirect_uris": [REDIRECT]})
    assert res.status_code == 429 and int(res.headers["retry-after"]) > 0


def test_the_mcp_events_are_platform_audit_events():
    from marvin.services.events.event_catalog import CATALOG_BY_TYPE

    for name in ("mcp_connection_authorized", "mcp_connection_revoked", "mcp_token_reuse_detected"):
        entry = CATALOG_BY_TYPE[name]
        assert (entry.scope, entry.audit_locked, entry.category) == ("platform", True, "Security")


def test_a_dev_refresh_revokes_copied_connected_apps(client, on, ws, db_session):
    from marvin.db.db_setup import engine
    from marvin.scripts.refresh_dev import revoke_copied_mcp_grants

    _reg, tokens = _connect(client, ws())
    with engine.begin() as conn:
        assert revoke_copied_mcp_grants(conn) >= 1
    assert _mcp(client, tokens["access_token"]).status_code == 401


@pytest.mark.parametrize("grant", ["authorization_code", "refresh_token"])
def test_a_request_that_read_before_another_used_it_gets_nothing(client, on, ws, db_session, grant):
    """Two exchanges of one code or refresh token that both read it unused: only the first is given tokens."""
    from marvin.db.db_setup import session_context
    from marvin.db.models.platform.oauth import OAuthAuthorizationRequestModel, OAuthClientModel, OAuthTokenModel

    user = ws()
    reg = _register(client)
    verifier, challenge = _pkce()
    code = _code(_consent(client, _ref(_authorize(client, reg, challenge)), user))
    form = {"code": code, "redirect_uri": REDIRECT, "code_verifier": verifier}
    if grant == "refresh_token":
        issued = client.post("/oauth/token", data={"grant_type": "authorization_code", **form}, headers=_basic(reg))
        form = {"refresh_token": issued.json()["refresh_token"]}

    def use(session):
        app_client = session.query(OAuthClientModel).filter_by(client_id=reg["client_id"]).one()
        if grant == "refresh_token":
            return svc.refresh(session, app_client, form, policy=on.policy)
        return svc.exchange_code(session, app_client, form, policy=on.policy, issuer=ISSUER)

    model = OAuthTokenModel if grant == "refresh_token" else OAuthAuthorizationRequestModel
    column = model.token_lookup if grant == "refresh_token" else model.code_lookup
    stale = db_session.query(model).filter(column == svc._hash(form.get("refresh_token") or code)).one()  # read while unused
    with session_context() as other:
        assert use(other)["access_token"]

    assert stale is not None
    with pytest.raises(svc.OAuthError):
        use(db_session)
    db_session.rollback()
