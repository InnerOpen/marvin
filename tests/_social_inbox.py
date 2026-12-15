# ruff: noqa: E402, F811 — fixtures are imported from the engine's tests
"""Fixtures and helpers that several test modules share, first written for ``test_social_inbox``."""

import pytest

pytest.importorskip("marvin_integration_sdk", reason="integrations SDK not installed (optional feature)")

from types import SimpleNamespace  # noqa: E402

from marvin.app import app  # noqa: E402
from marvin.core.dependencies import get_current_user  # noqa: E402
from marvin.db.models.groups.social_inbox import SocialInboxItemModel as Item  # noqa: E402
from marvin.db.models.users.roles import WorkspaceRole  # noqa: E402
from marvin.services.integrations.social_engagement import Settings, run_engagement  # noqa: E402
from tests import _content_role_gates as gates  # noqa: E402
from tests import _social_engagement as se  # noqa: E402

NOW, item, rule, logs = se.NOW, se.item, se.rule, se.logs
ws, nets, _types = se.ws, se.nets, se._types
LIVE, REHEARSAL, ANNOUNCE_ONLY = "on", "rehearsal", "off"  # the auto-reply mode every network is set to for a poll
API = "/api/groups/social-inbox"
ADMIN, EDITOR, VIEWER = WorkspaceRole.ADMIN, WorkspaceRole.EDITOR, WorkspaceRole.VIEWER


def rows(ws, **filters):
    ws.session.expire_all()
    return ws.session.query(Item).filter_by(group_id=ws.gid, **filters).order_by(Item.posted_at).all()


def by_id(ws, integration="m-main"):
    return {r.item_id: r for r in rows(ws, integration_slug=integration)}


def poll(ws, feed, *, settings=LIVE, network="mastodon", now=NOW):
    ws.nets[network].feed = feed
    se.mode(ws, settings)
    return run_engagement(ws.session, ws.gid, Settings(), now=now)


@pytest.fixture
def api(ws):
    """A client signed in as a member with a given role."""
    me = SimpleNamespace(gid=ws.gid, uid=ws.uid, slug="inbox")
    yield lambda role=ADMIN: gates._sign_in(me, role)
    app.dependency_overrides.pop(get_current_user, None)


def seed(ws, feed=None, *, network="mastodon", **kw):
    """Poll once (a rule so the poll reads) and return the stored rows by item id."""
    rule(ws, keywords="zzz-never-matches")
    poll(ws, feed if feed is not None else [item("c1"), item("c2", "Love it", handle="bob")], network=network, **kw)
    return by_id(ws, {"mastodon": "m-main", "bluesky": "b-main", "instagram": "ig"}[network])


# ── the list ─────────────────────────────────────────────────────────────────────────────────────────────────────


def listed(client, **params):
    res = client.get(API, params=params)
    assert res.status_code == 200, res.text
    return res.json()


# ── the actions ──────────────────────────────────────────────────────────────────────────────────────────────────


def post(client, ws, cid, action, body=None, *, integration="m-main"):
    row = by_id(ws, integration)[cid]
    return client.post(f"{API}/{row.id}/{action}", json=body) if body is not None else client.post(f"{API}/{row.id}/{action}")
