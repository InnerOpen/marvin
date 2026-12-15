# ruff: noqa: F811 — `ws` / `nets` are fixtures, not redefinitions
"""Fixtures and helpers that several test modules share, first written for ``test_social_inbox_webhooks``."""

import pytest

pytest.importorskip("marvin_integration_sdk", reason="integrations SDK not installed (optional feature)")

from datetime import UTC, datetime, timedelta  # noqa: E402

from marvin.db.models.groups.integrations import IntegrationModel  # noqa: E402
from marvin.db.models.groups.social_inbox import SocialInboxItemModel as Item  # noqa: E402
from tests import _social_engagement as se  # noqa: E402
from tests._social_engagement import ws  # noqa: F401, E402

PAYLOAD = {"object": "instagram", "entry": [{"id": "acct"}]}


def _dm(mid="mid-1", *, kind="message", text="Love this", sender="u-alice", when=None):
    when = when or datetime.now(UTC) - timedelta(minutes=1)
    return {
        "id": mid, "kind": kind, "author": {"id": sender, "handle": "", "name": ""}, "text": text,
        "created_at": when.isoformat(), "network": "instagram",
        "attachments": [{"type": "ig_post", "url": "https://cdn.example/p.jpg", "title": "A caption", "extra": "dropped"}],
    }  # fmt: skip


def _ig(ws):
    return ws.session.query(IntegrationModel).filter_by(group_id=ws.gid, slug="ig").one()


def _parser(ws, items):
    """The fake Instagram turns any delivery into `items` (and remembers what it was handed)."""
    seen = []

    def parse(payload, ctx):
        seen.append(payload)
        return items

    ws.nets["instagram"].inbox_items_from_webhook = parse
    return seen


def _rows(ws):
    ws.session.expire_all()
    return ws.session.query(Item).filter_by(group_id=ws.gid).order_by(Item.item_id).all()


def _dm_rule(ws, slug="r1", *, published=None, **data):
    """A published rule (its publish time a day before the engine's clock unless given): a rule answers only the direct messages
    written after it was published."""
    from marvin.db.models.platform.entries import Entries

    se.rule(ws, slug, **data)
    entry = ws.session.query(Entries).filter_by(group_id=ws.gid, slug=slug).one()
    entry.published_at = (published or se.NOW - timedelta(days=1)).replace(tzinfo=None)
    ws.session.commit()
