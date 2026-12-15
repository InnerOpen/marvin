"""Fixtures and helpers that several test modules share, first written for ``test_internal_entry_types``."""

import pytest

pytest.importorskip("marvin_integration_sdk", reason="integrations SDK not installed (optional feature)")

from types import SimpleNamespace  # noqa: E402

from marvin.db.models.platform.entries import Entries  # noqa: E402
from marvin.db.models.platform.entry_types import EntryTypes  # noqa: E402
from marvin.db.models.users.roles import WorkspaceRole  # noqa: E402
from marvin.services.entries.entry_service import EntryService  # noqa: E402
from tests import _content_role_gates as gates  # noqa: E402
from tests import _social_engagement as se  # noqa: E402

ws, nets, _types = se.ws, se.nets, se._types
API = "/api/platform"


@pytest.fixture
def content(ws):
    """The workspace with a normal type and entries, the rule type (internal), and the retired reply-log type (flagged by the migration)."""
    session, gid = ws.session, ws.gid
    note = EntryTypes(session=session, group_id=gid, slug="note", name="Note", schema_json={"fields": []})
    legacy = EntryTypes(session=session, group_id=gid, slug="social-reply-log", name="Social reply log", schema_json={"fields": []},
                        capabilities_json={"listed": False})  # fmt: skip
    session.add_all([note, legacy])
    session.commit()
    made = {}
    service = EntryService(session, gid, integration_id="test")
    for key, type_slug, status in (
        ("note_draft", "note", "draft"), ("note_pub", "note", "published"), ("note_inbox", "note", "inbox"),
        ("rule_draft", "social-auto-reply", "draft"), ("rule_pub", "social-auto-reply", "published"),
        ("rule_inbox", "social-auto-reply", "inbox"), ("iglog_pub", "social-reply-log", "published"),
    ):  # fmt: skip
        type_id = session.query(EntryTypes.id).filter_by(group_id=gid, slug=type_slug).scalar()
        data = {"keywords": "price", "reply": "hi"} if type_slug == "social-auto-reply" else {}
        made[key] = service.create({"entry_type_id": type_id, "title": key, "slug": key, "status": status, "data_json": data})
    session.commit()
    return SimpleNamespace(ws=ws, session=session, gid=gid, **made)


@pytest.fixture
def client(content):
    me = SimpleNamespace(gid=content.gid, uid=content.ws.uid, slug="listing")
    yield gates._sign_in(me, WorkspaceRole.ADMIN)
    from marvin.app import app
    from marvin.core.dependencies import get_current_user

    app.dependency_overrides.pop(get_current_user, None)


NOTES = {"note_draft", "note_pub", "note_inbox"}


# ── collections and the status lists ─────────────────────────────────────────────────────────────────────────────


def _entry(content, key):
    return content.session.get(Entries, getattr(content, key).id)
