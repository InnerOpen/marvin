"""Checking an API token: a database that can't answer is "try again" (503), never "bad credentials" (401).

A worker holds a long-lived token and treats a 401 as "my token is wrong", so a saturated connection pool or a restarting
database must not look like one. Only a token that is really unknown, revoked or disabled is a 401.
"""

import asyncio
import time
import uuid
from contextlib import contextmanager
from types import SimpleNamespace

import httpx
import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy import exc as sa_exc
from sqlalchemy import select

from marvin.app import app
from marvin.core.config import get_app_settings
from marvin.core.security import create_access_token
from marvin.db.db_setup import engine
from marvin.db.models.groups import Groups
from marvin.db.models.platform.event_log import EventLogModel
from marvin.db.models.users.users import LongLiveToken, Users
from marvin.db.models.users.workspace_members import WorkspaceMembers
from marvin.repos.users.long_live_tokens import LongLiveTokensRepository
from tests._no_workspace import _client, _group, _join, _user

PROBE = "/api/self/workspaces/current"  # any route behind get_current_user


@pytest.fixture
def worker(db_session):
    """A person with a personal API token, the way a worker holds one."""
    marker = uuid.uuid4().hex[:8]
    group = _group(db_session, f"Tv-{marker}")
    person = _user(db_session, f"{marker}-p", home=group.id, active=group.id)
    _join(db_session, person, group, "OWNER")
    db_session.commit()
    minted = _client(person).post("/api/self/api-tokens", json={"name": "worker"})
    assert minted.status_code in (200, 201), minted.text
    body = minted.json()
    yield SimpleNamespace(
        token=body["token"],
        token_id=body["id"],
        person=person,
        api=TestClient(app, headers={"Authorization": f"Bearer {body['token']}"}),
        session_api=TestClient(app, headers={"Authorization": f"Bearer {create_access_token({'sub': str(person.id)})}"}),
    )
    from marvin.services.group.group_purge import purge_group_dependents

    db_session.rollback()
    ids = db_session.execute(select(Users.id).where(Users.username.like(f"nw-{marker}%"))).scalars().all()
    db_session.execute(sa.delete(EventLogModel).where(EventLogModel.user_id.in_(ids)))
    db_session.execute(sa.delete(LongLiveToken).where(LongLiveToken.user_id.in_(ids)))
    db_session.execute(sa.delete(WorkspaceMembers).where(WorkspaceMembers.user_id.in_(ids)))
    db_session.execute(sa.delete(Users).where(Users.id.in_(ids)))
    purge_group_dependents(db_session, group.id)
    db_session.delete(db_session.get(Groups, group.id))
    db_session.commit()


@contextmanager
def full_pool(monkeypatch, timeout: float = 0.2):
    """Every connection the pool will lend is out, as when a burst of requests holds them all, and a request that asks
    gives up after a moment instead of the pool's thirty seconds."""
    monkeypatch.setattr(engine.pool, "_timeout", timeout)
    held = []
    try:
        while True:
            try:
                held.append(engine.pool.connect())
            except sa_exc.TimeoutError:
                break
        yield
    finally:
        for conn in held:
            conn.close()


def _db_error(kind):
    return {
        "operational": sa_exc.OperationalError("SELECT 1", {}, Exception("server closed the connection unexpectedly")),
        "interface": sa_exc.InterfaceError("SELECT 1", {}, Exception("connection already closed")),
        "disconnect": sa_exc.DisconnectionError("connection invalidated"),
        "pool": sa_exc.TimeoutError("QueuePool limit of size 5 overflow 10 reached, connection timed out, timeout 30.00"),
        "timeout": TimeoutError("timed out"),
    }[kind]


def _unavailable(res):
    assert res.status_code == 503, res.text
    assert res.headers.get("retry-after", "").isdigit()
    assert "Could not validate credentials" not in res.text
    assert "WWW-Authenticate" not in res.headers  # it is not asking the caller to sign in again


# ── a database that cannot answer ───────────────────────────────────────────


@pytest.mark.parametrize("kind", ["operational", "interface", "disconnect", "pool", "timeout"])
def test_a_database_error_while_checking_a_token_is_503_with_retry_after(worker, monkeypatch, kind):
    def broken(self, *args, **kwargs):
        raise _db_error(kind)

    monkeypatch.setattr(LongLiveTokensRepository, "validate_token", broken)
    _unavailable(worker.api.get(PROBE))


def test_a_full_connection_pool_is_503_for_a_valid_token(worker, monkeypatch):
    with full_pool(monkeypatch):
        _unavailable(worker.api.get(PROBE))
    assert worker.api.get(PROBE).status_code == 200  # the same token works the moment a connection is free


def test_a_full_connection_pool_is_503_for_a_signed_in_session_too(worker, monkeypatch):
    with full_pool(monkeypatch):
        _unavailable(worker.session_api.get(PROBE))
    assert worker.session_api.get(PROBE).status_code == 200


def test_waiting_for_a_connection_does_not_stop_the_server_answering_others(worker, monkeypatch):
    """The wait for a free connection happens in a worker thread. On the event loop it froze the whole server for the pool's
    timeout, and with it the closing of the sessions of requests already answered (which is what frees connections): the
    wait only ever ended in a timeout, one request after another."""

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as http:
            began = time.monotonic()

            async def get(path, after=0.0, **kwargs):
                await asyncio.sleep(after)
                res = await http.get(path, **kwargs)
                return res.status_code, time.monotonic() - began

            return await asyncio.gather(
                get(PROBE, headers={"Authorization": f"Bearer {worker.token}"}),
                get("/livez", after=0.5),
            )

    with full_pool(monkeypatch, timeout=3):
        (probe, probe_done), (live, live_done) = asyncio.run(scenario())
    assert probe == 503
    assert live == 200
    assert live_done < probe_done - 1.0, "the server answered nothing else while a token waited for a connection"


# ── a token that is really bad ──────────────────────────────────────────────


def test_an_unknown_token_is_still_401(worker):
    prefix = get_app_settings().SECURITY_TOKEN_PREFIX_USER
    res = TestClient(app, headers={"Authorization": f"Bearer {prefix}{uuid.uuid4().hex}"}).get(PROBE)
    assert res.status_code == 401
    assert res.json()["detail"] == "Could not validate credentials"
    assert res.headers["www-authenticate"] == "Bearer"


def test_a_revoked_token_is_still_401(worker):
    revoked = worker.session_api.post(f"/api/self/api-tokens/{worker.token_id}/revoke")
    assert revoked.status_code == 200, revoked.text
    res = worker.api.get(PROBE)
    assert res.status_code == 401
    assert res.json()["detail"] == "Could not validate credentials"


def test_no_token_is_still_401():
    assert TestClient(app).get(PROBE).status_code == 401


# ── a bug of ours ───────────────────────────────────────────────────────────


def test_an_unexpected_error_checking_a_token_is_500_not_bad_credentials(worker, monkeypatch):
    def broken(self, *args, **kwargs):
        raise RuntimeError("something in our own code")

    monkeypatch.setattr(LongLiveTokensRepository, "validate_token", broken)
    res = TestClient(app, headers=worker.api.headers, raise_server_exceptions=False).get(PROBE)
    assert res.status_code == 500
    assert "Could not validate credentials" not in res.text
