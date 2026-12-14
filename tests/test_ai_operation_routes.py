"""The AI handlers with no HTTP-level test: run an operation, compose an entry, reindex and report the search index.
The model provider is a fake; nothing leaves the process.
"""

import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from marvin.app import app
from marvin.db.models.groups.ai_executions import AIExecutionModel
from marvin.db.models.groups.ai_settings import WorkspaceAISettingsModel
from marvin.db.models.platform import Entries, EntryTypes
from marvin.db.models.users.roles import WorkspaceRole
from marvin.services.ai import embeddings, factory, reindex_jobs
from marvin.services.ai.base import CompletionResult
from tests.signed_in import team  # noqa: F401 — fixture

EXECUTE = "/api/ai/operations/generate-summary/execute"


class _Provider:
    provider_type = "openai"

    def __init__(self):
        self.answer: dict = {}
        self.fail_with: Exception | None = None
        self.prompts: list[str] = []

    def execute_operation(self, messages, model, output_schema, opts):
        self.prompts.append("\n".join(str(m.content) for m in messages))
        if self.fail_with:
            raise self.fail_with
        return dict(self.answer), CompletionResult(content="", prompt_tokens=3, completion_tokens=2, total_tokens=5, model=model)

    def embed(self, texts, model):
        return [[0.1, 0.2, 0.3] for _ in texts]


@pytest.fixture
def provider(monkeypatch) -> _Provider:
    fake = _Provider()
    monkeypatch.setattr(factory, "get_workspace_ai_provider", lambda *args: fake)
    monkeypatch.setattr(embeddings, "embedder_for", lambda _provider: (fake, "fake-embed"))
    return fake


@pytest.fixture
def note(db_session, team):  # noqa: F811
    """An entry type with one text field, and one entry of it."""
    entry_type = EntryTypes(
        session=db_session,
        group_id=team.gid,
        name="Note",
        slug=f"note-{team.gid.hex[:8]}",
        schema_json={"fields": [{"key": "body", "label": "Body", "type": "text"}]},
    )
    db_session.add(entry_type)
    db_session.flush()
    entry = Entries(session=db_session, group_id=team.gid, entry_type_id=entry_type.id, title="Waxing a jacket", slug="waxing", created_by=team.uid)
    db_session.add(entry)
    db_session.commit()
    return SimpleNamespace(type_slug=entry_type.slug, entry_id=entry.id)


def _executions(db_session, group_id) -> list[AIExecutionModel]:
    db_session.expire_all()
    return db_session.query(AIExecutionModel).filter_by(group_id=group_id).all()


def _run(note, **extra) -> dict:
    return {"entityType": "entry", "entityId": str(note.entry_id), "modelOverride": "fake-model", **extra}


# ── POST /operations/{slug}/execute ───────────────────────────────────


def test_execute_runs_the_operation_on_the_entry_and_records_it(db_session, team, provider, note):  # noqa: F811
    provider.answer = {"summary": "How to wax a jacket.", "word_count": 5}

    res = team.client(WorkspaceRole.AUTHOR).post(EXECUTE, json=_run(note))

    assert res.status_code == 200, res.text
    assert res.json()["status"] == "completed" and res.json()["outputJson"]["summary"] == "How to wax a jacket."
    assert "Waxing a jacket" in provider.prompts[0]
    [run] = _executions(db_session, team.gid)
    assert (run.operation_slug, run.total_tokens, run.triggered_by) == ("generate-summary", 5, team.uid)
    assert run.metadata_json["writeback"] in ("applied", "staged")


def test_execute_answers_the_caller_when_outputs_are_not_logged(db_session, team, provider, note):  # noqa: F811
    db_session.add(WorkspaceAISettingsModel(session=db_session, group_id=team.gid, logging_config={"log_outputs": False}))
    db_session.commit()
    provider.answer = {"summary": "How to wax a jacket.", "word_count": 5}

    res = team.client(WorkspaceRole.AUTHOR).post(EXECUTE, json=_run(note))

    assert res.status_code == 200, res.text
    assert res.json()["outputJson"] == provider.answer
    [run] = _executions(db_session, team.gid)
    assert run.status == "completed" and run.output_json is None


def test_execute_does_not_write_back_to_an_entry_the_caller_may_not_edit(db_session, team, provider, note):  # noqa: F811
    db_session.query(Entries).filter_by(id=note.entry_id).update({"created_by": None})
    db_session.commit()
    provider.answer = {"summary": "Someone else's entry.", "word_count": 3}

    res = team.client(WorkspaceRole.AUTHOR).post(EXECUTE, json=_run(note))

    assert res.status_code == 200, res.text
    [run] = _executions(db_session, team.gid)
    assert run.metadata_json["writeback"] == "not_permitted"
    assert db_session.get(Entries, note.entry_id).summary is None


def test_execute_below_the_operations_role_is_refused_before_the_model(db_session, team, provider, note):  # noqa: F811
    res = team.client(WorkspaceRole.VIEWER).post(EXECUTE, json=_run(note))

    assert res.status_code == 403, res.text
    assert provider.prompts == [] and _executions(db_session, team.gid) == []


def test_execute_an_unknown_operation_is_404(team, provider):  # noqa: F811
    res = team.client(WorkspaceRole.OWNER).post("/api/ai/operations/no-such-thing/execute", json={})

    assert res.status_code == 404, res.text


def test_execute_a_failing_model_call_is_502_and_recorded_as_failed(db_session, team, provider, note):  # noqa: F811
    provider.fail_with = RuntimeError("model is down")

    res = team.client(WorkspaceRole.AUTHOR).post(EXECUTE, json=_run(note))

    assert res.status_code == 502 and "model is down" in res.text
    [run] = _executions(db_session, team.gid)
    assert (run.status, run.error_message) == ("failed", "model is down")


# ── POST /compose-entry ───────────────────────────────────────────────


def test_compose_entry_saves_a_draft_from_the_models_fields(db_session, team, provider, note):  # noqa: F811
    provider.answer = {"title": "Proofing canvas", "body": "Warm the wax first.", "not_a_field": "dropped"}
    body = {"entryType": note.type_slug, "brief": "how to proof canvas", "modelOverride": "fake-model"}

    res = team.client(WorkspaceRole.AUTHOR).post("/api/ai/compose-entry", json=body)

    assert res.status_code == 200, res.text
    assert "how to proof canvas" in provider.prompts[0]
    db_session.expire_all()
    entry = db_session.get(Entries, uuid.UUID(res.json()["entryId"]))
    assert (entry.title, entry.status, entry.group_id) == ("Proofing canvas", "inbox", team.gid)
    assert entry.data_json == {"body": "Warm the wax first."}


@pytest.mark.parametrize(
    "role, entry_type, expected",
    [(WorkspaceRole.VIEWER, None, 403), (WorkspaceRole.AUTHOR, "no-such-type", 404)],
    ids=["viewer", "unknown-type"],
)
def test_compose_entry_refusals_create_nothing(db_session, team, provider, note, role, entry_type, expected):  # noqa: F811
    body = {"entryType": entry_type or note.type_slug, "brief": "anything"}

    res = team.client(role).post("/api/ai/compose-entry", json=body)

    assert res.status_code == expected, res.text
    assert provider.prompts == []
    assert db_session.query(Entries).filter_by(group_id=team.gid).count() == 1


# ── /embeddings/reindex and /embeddings/status ────────────────────────


def test_reindexing_an_entry_shows_up_in_the_index_status(db_session, team, provider, note):  # noqa: F811
    client = team.client(WorkspaceRole.EDITOR)
    before = client.get("/api/ai/embeddings/status").json()
    target = {"entityType": "entry", "entityId": str(note.entry_id)}
    draft = client.post("/api/ai/embeddings/reindex", json=target)
    assert (draft.status_code, draft.json()["entities_indexed"]) == (200, 0), "a draft stays out of search, as in a full reindex"
    db_session.query(Entries).filter_by(id=note.entry_id).update({"status": "published"})
    db_session.commit()

    res = client.post("/api/ai/embeddings/reindex", json=target)

    assert res.status_code == 200, res.text
    assert res.json()["entities_indexed"] == 1 and res.json()["chunks_indexed"] >= 1
    after = client.get("/api/ai/embeddings/status").json()
    assert (before["chunks"], before["items_indexed"]) == (0, 0)
    assert (after["items_indexed"], after["models"], after["running"]) == (1, ["fake-embed"], None)
    assert after["chunks"] == res.json()["chunks_indexed"] and after["indexable"] >= 1


@pytest.mark.parametrize("already_running, expected", [(False, 200), (True, 409)], ids=["starts", "already-running"])
def test_a_workspace_reindex_runs_in_the_background_once(monkeypatch, team, provider, already_running, expected):  # noqa: F811
    started: list = []
    monkeypatch.setattr(reindex_jobs, "start", lambda gid, uid, *, force: started.append((gid, force)) or not already_running)

    res = team.client(WorkspaceRole.EDITOR).post("/api/ai/embeddings/reindex", json={"scope": "workspace", "force": True})

    assert res.status_code == expected, res.text
    assert started == [(team.gid, True)]


def test_reindex_below_editor_is_refused(monkeypatch, team, provider):  # noqa: F811
    monkeypatch.setattr(reindex_jobs, "start", lambda *a, **k: pytest.fail("a refused caller started a reindex"))

    res = team.client(WorkspaceRole.AUTHOR).post("/api/ai/embeddings/reindex", json={"scope": "workspace"})

    assert res.status_code == 403, res.text


def test_index_status_needs_a_signed_in_user():
    assert TestClient(app).get("/api/ai/embeddings/status").status_code == 401
