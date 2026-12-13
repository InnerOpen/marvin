"""create_draft / update_draft: drafts whose fields the CALLER wrote (an assistant over MCP, or Marvin's own agent for
an exact edit), saved with no model of Marvin's — so they work whatever the workspace's AI provider, or with none."""

# ruff: noqa: F811 — the `ws` fixture is imported, then named as a parameter
import uuid

import pytest

from marvin.db.models.users.roles import WorkspaceRole
from tests.test_remote_mcp_oauth import ws  # noqa: F401 — the fixture

SCHEMA = {"fields": [{"key": "body", "label": "Body", "type": "text"}, {"key": "price", "label": "Price", "type": "number"}]}


@pytest.fixture
def events(monkeypatch):
    """Events captured instead of logged (a logged event would pin the test user in event_log)."""
    from marvin.services.event_bus_service.event_bus_service import EventBusService

    sent = []
    monkeypatch.setattr(EventBusService, "dispatch", lambda self, **kw: sent.append(kw))
    return sent


@pytest.fixture
def bench(db_session, ws, events):
    """An Editor's workspace with a Bench Note type and no AI provider at all."""
    from marvin.db.models.platform import EntryTypes

    editor = ws(role=WorkspaceRole.EDITOR)
    et = EntryTypes(session=db_session, group_id=editor.gid, name="Bench Note", slug="bench-note", schema_json=SCHEMA)
    db_session.add(et)
    db_session.commit()
    yield editor
    from marvin.db.models.groups.ai_settings import WorkspaceAISettingsModel
    from marvin.db.models.platform import Entries

    db_session.rollback()
    db_session.query(Entries).filter(Entries.group_id == editor.gid).delete()
    db_session.query(EntryTypes).filter(EntryTypes.group_id == editor.gid).delete()
    db_session.query(WorkspaceAISettingsModel).filter_by(group_id=editor.gid).delete()
    db_session.commit()


def _invoke(db_session, w, name, args):
    from marvin.repos.all_repositories import get_repositories
    from marvin.services.ai.tool_gateway import invoke_unattended

    user = get_repositories(db_session, group_id=None).users.get_one(w.uid, "id", any_case=False)
    return invoke_unattended(db_session, w.gid, user, name, args, source="mcp")


def _approval(db_session, w, mode):
    from marvin.db.models.groups.ai_settings import WorkspaceAISettingsModel

    db_session.add(WorkspaceAISettingsModel(session=db_session, group_id=w.gid, approval_mode=mode))
    db_session.commit()


def test_create_draft_saves_an_inbox_draft_with_no_ai_provider(db_session, bench, events):
    from marvin.db.models.platform import Entries
    from marvin.services.event_bus_service.event_types import EventTypes

    out = _invoke(db_session, bench, "create_draft", {"entry_type": "bench-note", "title": "Built to Wear", "summary": "On repair.",
                                                      "fields": {"body": "Read the wear first.", "price": 0}, "tags": ["Repair"]})  # fmt: skip
    assert "error" not in out, out
    entry = db_session.get(Entries, uuid.UUID(out["entryId"]))
    assert entry.status == "inbox" and entry.title == "Built to Wear" and entry.data_json == {"body": "Read the wear first.", "price": 0}
    assert "repair" in [t.lower() for t in entry.tag_names] and out["reviewLink"].startswith("[")
    assert EventTypes.entry_created in [e["event_type"] for e in events]  # smart collections, the search index…


def test_create_draft_refuses_fields_the_type_does_not_have(db_session, bench):
    out = _invoke(db_session, bench, "create_draft", {"entry_type": "bench-note", "title": "X", "fields": {"colour": "blue"}})
    assert "colour is not a field of 'bench-note'" in out["error"] and "body" in out["error"]
    assert "title is required" in _invoke(db_session, bench, "create_draft", {"entry_type": "bench-note", "title": " "})["error"]
    assert "not found" in _invoke(db_session, bench, "create_draft", {"entry_type": "nope", "title": "X"})["error"]


def test_an_unknown_field_names_the_field_it_most_likely_meant(db_session, bench):
    out = _invoke(db_session, bench, "create_draft", {"entry_type": "bench-note", "title": "X", "fields": {"body_url": "x"}})
    assert "body_url is not a field of 'bench-note'. Did you mean 'body'?" in out["error"] and "Its fields: body, price" in out["error"]
    out = _invoke(db_session, bench, "create_draft", {"entry_type": "bench-note", "title": "X", "fields": {"colour": "blue"}})
    assert "Did you mean" not in out["error"]  # nothing close: no guess
    out = _invoke(db_session, bench, "create_draft", {"entry_type": "bench-note", "title": "X", "fields": {"body_url": 1, "colour": 2}})
    assert "body_url, colour are not fields of 'bench-note'. Did you mean 'body' for body_url?" in out["error"]


def test_closest_field():
    from marvin.services.ai.authoring import closest_field

    fields = ["image", "medium", "size", "price", "valid"]
    assert closest_field("image_url", fields) == "image"
    assert closest_field("imageUrl", fields) == "image"
    assert closest_field("image_ids", fields) == "image"
    assert closest_field("Image", fields) == "image"
    assert closest_field("prices", fields) == "price"  # a near spelling
    assert closest_field("valid_id", fields) == "valid"
    assert closest_field("colour", fields) is None


def test_a_change_result_says_what_its_outcome_means():
    from marvin.services.ai.tools.builtins_authoring import STAGED_MESSAGE, _with_message

    assert _with_message({"outcome": "staged"})["message"] == STAGED_MESSAGE
    assert _with_message({"outcome": "unchanged"})["message"].startswith("Nothing to change")
    assert _with_message({"error": "x"}) == {"error": "x"}  # no outcome, no message


def test_draft_results_say_what_happened(db_session, bench):
    """`message` says in words what the outcome means, so a staged change is never reported as made."""
    from marvin.services.ai.tools.builtins_authoring import SAVED_MESSAGE, STAGED_MESSAGE, UPDATED_MESSAGE

    made = _invoke(db_session, bench, "create_draft", {"entry_type": "bench-note", "title": "T", "fields": {"body": "old"}})
    assert made["message"] == SAVED_MESSAGE == "Saved as an inbox draft: nothing is published."
    _approval(db_session, bench, "suggest-only")
    staged = _invoke(db_session, bench, "update_draft", {"entry": made["entryId"], "fields": {"body": "new"}})
    assert staged["outcome"] == "staged" and staged["message"] == STAGED_MESSAGE == "Proposed, waiting for your approval: nothing has changed yet."
    from marvin.db.models.groups.ai_settings import WorkspaceAISettingsModel

    db_session.query(WorkspaceAISettingsModel).filter_by(group_id=bench.gid).update({"approval_mode": "allow-draft-update"})
    db_session.commit()
    applied = _invoke(db_session, bench, "update_draft", {"entry": made["entryId"], "fields": {"body": "new"}})
    assert applied["outcome"] == "applied" and applied["message"] == UPDATED_MESSAGE


def test_update_draft_changes_only_what_it_is_given(db_session, bench):
    from marvin.db.models.platform import Entries

    _approval(db_session, bench, "allow-draft-update")
    made = _invoke(db_session, bench, "create_draft", {"entry_type": "bench-note", "title": "T", "fields": {"body": "old", "price": 1}})
    out = _invoke(db_session, bench, "update_draft", {"entry": made["entryId"], "fields": {"price": 450}})
    assert out["outcome"] == "applied", out
    db_session.expire_all()
    assert db_session.get(Entries, uuid.UUID(made["entryId"])).data_json == {"body": "old", "price": 450}


def test_update_draft_reads_back_what_it_saved(db_session, bench):
    """The answer keeps its keys and gains `saved`: the stored values (applied) or the proposed ones (staged)."""
    _approval(db_session, bench, "allow-draft-update")
    made = _invoke(db_session, bench, "create_draft", {"entry_type": "bench-note", "title": "T", "fields": {"body": "old", "price": 1}})
    out = _invoke(db_session, bench, "update_draft", {"entry": made["entryId"], "title": "New title", "fields": {"price": 450}})
    assert {"entryId", "outcome", "changed", "warnings", "editUrl", "reviewLink"} <= set(out)
    assert out["saved"]["title"] == "New title" and out["saved"]["fields"] == {"price": 450} and out["saved"]["status"] == "inbox"


def test_update_draft_follows_the_approval_policy_and_leaves_published_entries_alone(db_session, bench):
    from marvin.db.models.platform import Entries

    _approval(db_session, bench, "suggest-only")
    made = _invoke(db_session, bench, "create_draft", {"entry_type": "bench-note", "title": "T", "fields": {"body": "old"}})
    staged = _invoke(db_session, bench, "update_draft", {"entry": made["entryId"], "fields": {"body": "new"}})
    assert staged["outcome"] == "staged" and staged["saved"] == {"fields": {"body": "new"}, "status": "proposed for review"}
    db_session.expire_all()
    entry = db_session.get(Entries, uuid.UUID(made["entryId"]))
    assert entry.data_json == {"body": "old"} and entry.suggestion_json["data_json.body"] == "new"

    entry.status = "published"
    db_session.commit()
    refused = _invoke(db_session, bench, "update_draft", {"entry": made["entryId"], "fields": {"body": "x"}})
    assert "is published" in refused["error"]


def test_a_viewer_cannot_create_drafts(db_session, ws, events):
    viewer = ws(role=WorkspaceRole.VIEWER)
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as refused:
        _invoke(db_session, viewer, "create_draft", {"entry_type": "bench-note", "title": "X"})
    assert refused.value.status_code == 403


def test_create_draft_refuses_another_workspaces_asset(db_session, ws, bench):
    from marvin.db.models.platform import Assets, Entries

    other = ws(role=WorkspaceRole.EDITOR)
    theirs = Assets(
        session=db_session, group_id=other.gid, slug="theirs", name="theirs", original_filename="p.png", filename="p.png",
        extension="png", file_size=1, mime_type="image/png", asset_type="image", checksum="c", storage_provider="local",
        storage_key=f"{other.gid}/p.png", uploaded_by=other.uid,
    )  # fmt: skip
    db_session.add(theirs)
    db_session.commit()
    try:
        out = _invoke(db_session, bench, "create_draft", {"entry_type": "bench-note", "title": "X", "assets": [str(theirs.id)]})

        assert "not found in this workspace" in out.get("error", "")
        assert db_session.query(Entries).filter(Entries.group_id == bench.gid).count() == 0
    finally:
        db_session.rollback()
        db_session.query(Assets).filter(Assets.group_id == other.gid).delete()
        db_session.commit()
