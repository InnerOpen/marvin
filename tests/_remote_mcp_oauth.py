"""Fixtures and helpers that several test modules share, first written for ``test_remote_mcp_oauth``."""

import base64
import hashlib
import json
import secrets
import uuid
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from marvin.app import app
from marvin.core.security import create_access_token
from marvin.db.models.users.roles import WorkspaceRole
from marvin.services import platform_policy
from marvin.services.mcp_remote import limits

REDIRECT = "http://127.0.0.1:53682/cb"
ISSUER = "http://testserver"
RESOURCE = f"{ISSUER}/mcp"


@pytest.fixture
def on(monkeypatch):
    """Remote MCP switched on, rate limits fresh, events captured."""
    from marvin.services.event_bus_service.event_bus_service import EventBusService

    policy = platform_policy.RemoteMcpPolicy(True, 60, 30, 180, (), True)
    monkeypatch.setattr(platform_policy, "remote_mcp", lambda: policy)
    limits.reset()
    sent = []
    monkeypatch.setattr(EventBusService, "dispatch", lambda self, **kw: sent.append(kw))
    return SimpleNamespace(policy=policy, events=sent)


def _workspace(db_session, label, role: WorkspaceRole | None):
    from marvin.db.models.groups import Groups
    from marvin.db.models.users import Users
    from marvin.db.models.users.workspace_members import WorkspaceMembers

    gid, uid = uuid.uuid4(), uuid.uuid4()
    marker = gid.hex[:8]
    g = Groups(session=db_session, name=f"{label} {marker}", slug=f"{label.lower()}-{marker}")
    g.id = gid
    db_session.add(g)
    db_session.flush()
    db_session.execute(
        sa.insert(Users.__table__).values(
            id=uid, group_id=gid, full_name=f"{label} User", username=f"u-{marker}", email=f"u-{marker}@x.test",
            auth_method="MARVIN", is_superuser=False, platform_role="NONE", admin=False, password="x",
        )
    )  # fmt: skip
    if role is not None:
        db_session.add(WorkspaceMembers(session=db_session, user_id=uid, group_id=gid, workspace_role=role))
    db_session.commit()
    return SimpleNamespace(gid=gid, uid=uid, jwt=create_access_token({"sub": str(uid)}))


@pytest.fixture
def ws(db_session):
    made = []

    def make(label="Mcp", role=WorkspaceRole.OWNER):
        w = _workspace(db_session, label, role)
        made.append(w)
        return w

    yield make
    from marvin.db.models.groups import Groups
    from marvin.db.models.platform.oauth import OAuthAuthorizationRequestModel, OAuthClientModel, OAuthGrantModel, OAuthTokenModel
    from marvin.db.models.users import Users
    from marvin.db.models.users.workspace_members import WorkspaceMembers

    db_session.rollback()
    for w in made:
        grants = [g for (g,) in db_session.query(OAuthGrantModel.id).filter(OAuthGrantModel.user_id == w.uid)]
        db_session.query(OAuthTokenModel).filter(OAuthTokenModel.grant_id.in_(grants)).delete(synchronize_session=False)
        db_session.query(OAuthAuthorizationRequestModel).filter(OAuthAuthorizationRequestModel.user_id == w.uid).delete(synchronize_session=False)
        db_session.query(OAuthGrantModel).filter(OAuthGrantModel.user_id == w.uid).delete(synchronize_session=False)
        db_session.query(WorkspaceMembers).filter(WorkspaceMembers.user_id == w.uid).delete()
        db_session.query(Users).filter(Users.id == w.uid).delete()
        db_session.query(Groups).filter(Groups.id == w.gid).delete()
    db_session.query(OAuthAuthorizationRequestModel).filter(OAuthAuthorizationRequestModel.user_id.is_(None)).delete(synchronize_session=False)
    db_session.query(OAuthClientModel).filter(OAuthClientModel.client_name.like("Test %")).delete(synchronize_session=False)
    db_session.commit()


@pytest.fixture
def client():
    """The app with the remote MCP sessions running, as its lifespan runs them (without the rest of the lifespan)."""
    from contextlib import asynccontextmanager

    from starlette.applications import Starlette
    from starlette.routing import Mount

    from marvin.services.mcp_remote.transport import transport

    @asynccontextmanager
    async def lifespan(_app):
        async with transport.running():
            yield

    with TestClient(Starlette(routes=[Mount("/", app=app)], lifespan=lifespan), follow_redirects=False) as running:
        yield running


def _register(client, **body):
    res = client.post("/oauth/register", json={"client_name": "Test Claude", "redirect_uris": [REDIRECT], **body})
    assert res.status_code == 201, res.text
    return res.json()


def _pkce():
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def _authorize(client, reg, challenge, **params):
    query = {"response_type": "code", "client_id": reg["client_id"], "redirect_uri": REDIRECT, "state": "s-1", "code_challenge": challenge,
             "code_challenge_method": "S256", "resource": RESOURCE, **params}  # fmt: skip
    return client.get("/oauth/authorize", params={k: v for k, v in query.items() if v is not None})


def _ref(res) -> str:
    assert res.status_code == 302, res.text
    location = res.headers["location"]
    assert "/oauth/consent?req=" in location
    return parse_qs(urlsplit(location).query)["req"][0]


def _consent(client, ref, user, *, access="read", workspace=None, nonce=None, decision="approve"):
    auth = {"Authorization": f"Bearer {user.jwt}"}
    view = client.get(f"/api/oauth/requests/{ref}", headers=auth)
    assert view.status_code == 200, view.text
    body = {"consentNonce": nonce or view.json()["consentNonce"], "workspaceId": str(workspace or user.gid), "access": access}
    return client.post(f"/api/oauth/requests/{ref}/{decision}", json=body, headers=auth)


def _code(res) -> str:
    assert res.status_code == 200, res.text
    q = parse_qs(urlsplit(res.json()["redirectTo"]).query)
    assert q["state"] == ["s-1"] and q["iss"] == [ISSUER]
    return q["code"][0]


def _basic(reg) -> dict:
    raw = f"{reg['client_id']}:{reg['client_secret']}".encode()
    return {"Authorization": f"Basic {base64.b64encode(raw).decode()}"}


def _connect(client, user, *, access="read", reg=None):
    reg = reg or _register(client)
    verifier, challenge = _pkce()
    code = _code(_consent(client, _ref(_authorize(client, reg, challenge)), user, access=access))
    tokens = client.post("/oauth/token", data={"grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT, "code_verifier": verifier},
                         headers=_basic(reg))  # fmt: skip
    assert tokens.status_code == 200, tokens.text
    return reg, tokens.json()


MCP_ACCEPT = {"Accept": "application/json, text/event-stream"}
INIT_PARAMS = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}


def _mcp(client, token, method="initialize", params=None, *, session=None, rpc_id=1):
    """One JSON-RPC request to /mcp (a notification when rpc_id is None)."""
    headers = {**MCP_ACCEPT, **({"Authorization": f"Bearer {token}"} if token else {}), **({"mcp-session-id": session} if session else {})}
    message = {"jsonrpc": "2.0", "method": method, "params": INIT_PARAMS if params is None and method == "initialize" else params or {}}
    if rpc_id is not None:
        message["id"] = rpc_id
    return client.post("/mcp", json=message, headers=headers)


def _rpc_body(res) -> dict:
    """The JSON-RPC answer, from an SSE stream (the last data line) or plain JSON."""
    assert res.status_code == 200, res.text
    if res.headers["content-type"].startswith("text/event-stream"):
        data = [line[5:].strip() for line in res.text.splitlines() if line.startswith("data:")]
        return json.loads(data[-1])
    return res.json()


def _open_session(client, token) -> str:
    """initialize + notifications/initialized; returns the session id."""
    init = _mcp(client, token)
    assert _rpc_body(init)["result"]["serverInfo"]["name"] == "Marvin"
    session = init.headers["mcp-session-id"]
    assert _mcp(client, token, "notifications/initialized", session=session, rpc_id=None).status_code == 202
    return session
