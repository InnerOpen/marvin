"""Fixtures and helpers that several test modules share, first written for ``test_social_engagement``."""

import pytest

pytest.importorskip("marvin_integration_sdk", reason="integrations SDK not installed (optional feature)")

import uuid  # noqa: E402
from datetime import UTC, datetime, timedelta  # noqa: E402

from marvin_integration_sdk import INTEGRATION_REGISTRY, IntegrationError, IntegrationProvider, ProviderAction  # noqa: E402

from marvin.db.models.groups.groups import Groups  # noqa: E402
from marvin.db.models.groups.integrations import IntegrationModel  # noqa: E402
from marvin.db.models.groups.social_inbox import SocialInboxItemModel as Item  # noqa: E402
from marvin.db.models.platform.entry_types import EntryTypes  # noqa: E402
from marvin.db.models.platform.scheduled_tasks import ScheduledTaskModel  # noqa: E402
from marvin.db.models.users.users import Users  # noqa: E402
from marvin.services.entries.entry_service import EntryService  # noqa: E402
from marvin.services.integrations import social_engagement as engine  # noqa: E402
from marvin.services.integrations import social_setup  # noqa: E402
from marvin.services.integrations.social_engagement import (  # noqa: E402
    EngineCallError,  # noqa: F401, E402
    Settings,
    run_engagement,
)

LIVE = Settings()

# ── fakes ────────────────────────────────────────────────────────────────────────────────────────────────────────

NOW = datetime(2026, 10, 20, 12, 0, tzinfo=UTC)


def item(cid, text="What is the price?", *, kind="comment", post="p1", handle="alice", author_id=None, age_hours=1, network="x"):
    return {
        "id": cid, "kind": kind, "post_id": post, "post_url": f"https://{network}.example/p/{post}",
        "author": {"id": author_id or f"u-{handle}", "handle": handle, "name": handle.title()}, "text": text,
        "created_at": (NOW - timedelta(hours=age_hours)).isoformat().replace("+00:00", "Z"), "url": f"https://{network}.example/c/{cid}",
        "network": network,
    }  # fmt: skip


def make_network(slug, *, with_like=True, gated=True):
    """A fake network. `feed` is what social.comments reads (the cursor is how many items were read); `refuse` maps
    (comment_id, private) — or ("message", person id) — to an IntegrationError code; `fail_comments` makes the read raise."""
    actions = [
        ProviderAction(key="comments", label="Comments", capability="social.comments"),
        ProviderAction(key="reply", label="Reply", capability="social.reply", requires_approval=gated),
        ProviderAction(key="hide", label="Hide", capability="social.hide"),
        ProviderAction(key="delete", label="Delete", capability="social.delete_comment", requires_approval=gated),
        ProviderAction(key="repost", label="Repost", capability="social.repost", requires_approval=gated),
        ProviderAction(key="message", label="Message", capability="social.message", requires_approval=gated),
        ProviderAction(key="refund", label="Not social"),
    ]
    if with_like:
        actions.append(ProviderAction(key="like", label="Like", capability="social.like"))

    class _Net(IntegrationProvider):
        name = f"Fake {slug}"

        def __init__(self):
            self.feed: list[dict] = []
            self.calls: list[tuple[str, dict]] = []
            self.done: list[tuple[str, dict]] = []
            self.refuse: dict = {}
            self.fail_comments: str | None = None
            self.bad_cursor = False

        def sent(self, key="reply"):
            """What the network delivered: the non-dry-run calls that were not refused."""
            return [a for k, a in self.done if k == key]

        def run_action(self, key, args, ctx):
            self.calls.append((key, dict(args)))
            out = self._act(key, args)
            if key != "comments" and not args.get("dry_run"):
                self.done.append((key, dict(args)))
            return out

        def _act(self, key, args):
            if key == "comments":
                if self.fail_comments:
                    raise IntegrationError(self.fail_comments, code="unknown")
                if args.get("since") and self.bad_cursor:
                    raise IntegrationError("cursor rejected", code="invalid_cursor")
                start = int(args["since"]) if args.get("since") else 0
                kinds = args.get("kinds") or ["comment", "reply", "mention"]
                return {"items": [i for i in self.feed[start:] if i["kind"] in kinds][: args.get("limit", 50)], "cursor": str(len(self.feed))}
            if key == "reply":
                code = self.refuse.get((args["comment_id"], args.get("private", True)))
                if code:
                    raise IntegrationError(f"{slug} refused: {code}", code=code)
                if args["dry_run"]:
                    return {"replied": False, "network": slug, "would_reply": {"text": args["text"], "private": args["private"]}}
                return {"replied": True, "reply_id": f"r-{args['comment_id']}-{'p' if args['private'] else 'pub'}", "private": args["private"],
                        "url": None if args["private"] else f"https://{slug}.example/r", "network": slug}  # fmt: skip
            if key == "like":
                return {"liked": True, "network": slug}
            if key == "hide":
                return {"hidden": args.get("hidden", True), "network": slug}
            if key == "delete":
                return {"deleted": True, "network": slug}
            if key == "repost":
                return {"reposted": True, "url": f"https://{slug}.example/b", "network": slug}
            if key == "message":
                code = self.refuse.get(("message", (args.get("to") or {}).get("id")))
                if code:
                    raise IntegrationError(f"{slug} refused: {code}", code=code)
                if args["dry_run"]:
                    return {"sent": False, "network": slug}
                return {"sent": True, "message_id": "m1", "network": slug}
            raise AssertionError(key)

    _Net.slug = slug
    _Net.actions = tuple(actions)
    return _Net()


@pytest.fixture
def nets(monkeypatch):
    found = {"mastodon": make_network("mastodon"), "bluesky": make_network("bluesky", with_like=False), "instagram": make_network("instagram")}
    for slug, provider in found.items():
        monkeypatch.setitem(INTEGRATION_REGISTRY, slug, provider)
    monkeypatch.setattr("marvin.services.secrets.resolver.resolve_secret", lambda ref, gid=None: "tok")
    return found


@pytest.fixture
def ws(db_session, nets):
    """A workspace with a mastodon, a bluesky and an instagram connection, and a user."""
    gid = uuid.uuid4()
    marker = gid.hex[:8]
    group = Groups(session=db_session, name=f"engage-{marker}", slug=f"engage-{marker}")
    group.id = gid
    db_session.add(group)
    db_session.flush()
    uid = uuid.uuid4()
    db_session.execute(
        Users.__table__.insert().values(
            id=uid, group_id=gid, username=f"u-{marker}", email=f"u-{marker}@t.test", full_name="U", password="x",
            is_superuser=False, platform_role="NONE", auth_method="MARVIN",
        )
    )  # fmt: skip
    for slug, provider in (("m-main", "mastodon"), ("b-main", "bluesky"), ("ig", "instagram")):
        # every network is switched on: the tests that rehearse or switch one off say so (`mode`)
        db_session.add(
            IntegrationModel(
                session=db_session, group_id=gid, provider=provider, name=slug, slug=slug, enabled=True, config={},
                state={"social": {"auto_reply": "on"}},
            )
        )  # fmt: skip
    db_session.commit()
    yield type("WS", (), {"gid": gid, "session": db_session, "uid": uid, "nets": nets})
    db_session.rollback()
    from marvin.services.group.group_purge import purge_group_dependents

    db_session.query(IntegrationModel).filter(IntegrationModel.group_id == gid).delete()
    purge_group_dependents(db_session, gid)
    db_session.execute(Users.__table__.delete().where(Users.id == uid))
    db_session.query(Groups).filter(Groups.id == gid).delete()
    db_session.commit()


@pytest.fixture(autouse=True)
def _types(ws):
    """The workspace has the rule type (Marvin makes it on first need)."""
    social_setup.ensure_rule_type(ws.session, ws.gid)


def _entry(ws, type_slug, slug, data, *, status="published"):
    type_id = ws.session.query(EntryTypes.id).filter_by(group_id=ws.gid, slug=type_slug).scalar()
    EntryService(ws.session, ws.gid, integration_id="test").create(
        {"entry_type_id": type_id, "title": slug, "slug": slug, "status": status, "data_json": data}
    )
    ws.session.commit()


def rule(ws, slug="r1", *, status="published", **data):
    data = {"keywords": "price", "reply": "Check the link in bio.", **data}
    _entry(ws, "social-auto-reply", slug, data, status=status)


def run(ws, settings=LIVE, **kw):
    return run_engagement(ws.session, ws.gid, settings, now=kw.pop("now", NOW))


def logs(ws, *, rehearsal=None):
    """The replies recorded on inbox items, as plain dicts (the item is the reply log)."""
    ws.session.expire_all()
    rows = [
        {
            "comment_id": i.item_id, "integration": i.integration_slug, "rule": i.reply_rule, "mode": i.reply_mode,
            "rehearsal": i.reply_rehearsal, "reply_id": i.reply_id, "reply": i.reply_text, "note": i.reply_note, "by": i.replied_by,
        }
        for i in ws.session.query(Item).filter(Item.group_id == ws.gid, Item.replied_at.isnot(None)).order_by(Item.replied_at, Item.item_id)
    ]  # fmt: skip
    return [r for r in rows if rehearsal is None or r["rehearsal"] is rehearsal]


def mode(ws, value, *slugs):
    """Set the auto-reply mode of these integrations (every one when none is named)."""
    for slug in slugs or ("m-main", "b-main", "ig"):
        social_setup.set_mode(ws.session, ws.session.query(IntegrationModel).filter_by(group_id=ws.gid, slug=slug).one(), value)


def state(ws, slug):
    ws.session.expire_all()
    return ws.session.query(IntegrationModel).filter_by(group_id=ws.gid, slug=slug).one().state


# ── the narrow approval path ─────────────────────────────────────────────────────────────────────────────────────


def _net(ws):
    row = ws.session.query(IntegrationModel).filter_by(group_id=ws.gid, slug="m-main").one()
    return engine._Network(ws.session, ws.gid, row, ws.nets["mastodon"])


# ── the scheduled task ───────────────────────────────────────────────────────────────────────────────────────────


def _task(ws, config):
    """A real engine task row (the handler maps an old `rehearsal` setting on it)."""
    task = ScheduledTaskModel(
        session=ws.session, group_id=ws.gid, name="Social engagement", slug=f"social-engagement-{uuid.uuid4().hex[:6]}", enabled=True,
        schedule_type="interval", schedule_config={"interval_seconds": 300}, task_type="social_engagement", task_config=config,
    )  # fmt: skip
    ws.session.add(task)
    ws.session.commit()
    return task
