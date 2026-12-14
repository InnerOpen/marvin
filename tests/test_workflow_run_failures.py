"""A workflow run that fails says so: its error is kept, and a step that cannot do its job does not report success."""

import importlib
from types import SimpleNamespace
from uuid import uuid4

import pytest

from marvin.services.automation import engine
from marvin.services.automation.runner import AutomationActionError
from tests.workflow_fakes import fake_workflow


class _Recorder:
    def __init__(self):
        self.finished = []

    def start(self, *a, **k):
        return uuid4()

    def action(self, *a, **k): ...

    def finish(self, exec_id, **kw):
        self.finished.append(kw)


def _run(session, monkeypatch, resolve, run_action=lambda *a, **k: {}):
    announced = []
    monkeypatch.setattr("marvin.services.automation.selector.resolve_target_entities", resolve)
    monkeypatch.setattr("marvin.services.automation.selector.entity_ref", lambda ent, kind: ent)
    monkeypatch.setattr(engine, "target_row_context", lambda session, gid, kind, ent: {"id": str(ent["id"])}, raising=False)
    monkeypatch.setattr(engine, "_announce_start", lambda *a, **k: None)
    monkeypatch.setattr(engine, "_announce", lambda session, gid, automation, ok, *a, **k: announced.append(ok))
    monkeypatch.setattr(engine, "manual_context", lambda *a, **k: {"event": {}, "previous": {}, "depth": 0})
    monkeypatch.setattr(engine, "resolve_authorizer_role", lambda *a, **k: 4)
    workflow = fake_workflow(
        id=uuid4(),
        slug="w",
        name="W",
        definition={"trigger": {"type": "manual"}, "target": {"entity": "entry"}, "actions": [{"kind": "x"}]},
    )
    recorder = _Recorder()
    out = engine.run_automation_now(session, uuid4(), workflow, run_action=run_action, recorder=recorder)
    return out, recorder, announced


def test_a_target_query_that_raises_is_a_failed_run_not_an_empty_one(db_session, monkeypatch):
    def broken(*a, **k):
        raise ValueError("no such field")

    out, recorder, announced = _run(db_session, monkeypatch, broken)

    assert out["ok"] is False and announced == [False]
    assert recorder.finished[0]["status"] == "failed" and "no such field" in recorder.finished[0]["error"]


def test_a_target_run_keeps_the_first_failing_rows_error(db_session, monkeypatch):
    def fail(session, group_id, action, context, **kw):
        raise AutomationActionError(f"boom {context['event']['entity_id']}")

    out, recorder, _ = _run(db_session, monkeypatch, lambda *a, **k: ([{"id": 1}, {"id": 2}], 2), run_action=fail)

    assert out["ok"] is False
    assert recorder.finished[0]["error"] == "boom 1"


def test_a_webhook_step_whose_secret_is_gone_sends_nothing(monkeypatch):
    import httpx

    from marvin.services.automation.actions.webhook import run_webhook

    sent = []
    monkeypatch.setattr("marvin.services.secrets.resolver.resolve_secret", lambda *a: None)
    monkeypatch.setattr(httpx, "request", lambda *a, **k: sent.append(a))

    with pytest.raises(AutomationActionError, match="no value"):
        run_webhook(SimpleNamespace(), uuid4(), {"url": "https://example.com/h", "secret_ref": "GONE"}, {"event": {}, "previous": {}})
    assert sent == []


def test_the_resync_step_resyncs_its_own_workspace(db_session, monkeypatch):
    from marvin.db.models.groups import Groups
    from marvin.db.models.platform.collections import Collections
    from marvin.services.automation.actions.handler import run_handler

    seen = []
    monkeypatch.setattr("marvin.services.collections.smart_collections.sync_collection", lambda s, gid, c: seen.append(gid) or 1)
    groups = []
    for _ in range(2):
        gid = uuid4()
        group = Groups(session=db_session, name=f"rs-{gid.hex[:8]}", slug=f"rs-{gid.hex[:8]}")
        group.id = gid
        db_session.add(group)
        db_session.flush()
        db_session.add(Collections(session=db_session, group_id=gid, name="S", slug=f"s-{gid.hex[:8]}", is_smart=True))
        groups.append(gid)
    db_session.commit()
    try:
        out = run_handler(db_session, groups[0], {"task": "resync_smart_collections"}, {"event": {}, "previous": {}})
        assert out["result"].startswith("Reconciled 1 smart collection") and seen == [groups[0]]
    finally:
        db_session.query(Collections).filter(Collections.group_id.in_(groups)).delete()
        db_session.query(Groups).filter(Groups.id.in_(groups)).delete()
        db_session.commit()


def test_run_history_names_capability_steps_and_item_targets(monkeypatch):
    from marvin.services.automation.recorder import ExecutionRecorder, _action_label

    capability = {"kind": "integration", "integration": "slack", "capability": "notify"}
    assert _action_label(capability) == "slack.notify"

    rows = []
    session = SimpleNamespace(add=rows.append, commit=lambda: None, rollback=lambda: None)
    models = importlib.import_module("marvin.db.models.groups.automation_executions")
    monkeypatch.setattr(models, "AutomationActionExecutionModel", lambda **kw: SimpleNamespace(**kw))
    asset = {"id": str(uuid4()), "entity": "asset"}
    ExecutionRecorder(session, uuid4()).action(
        uuid4(), target_index=0, target_ref=asset, action_index=0, action=capability, status="success", error=None, duration_ms=1
    )
    assert [(row.target_entity_type, row.target_entity_id) for row in rows] == [("asset", asset["id"])]


def test_one_failing_resume_does_not_stop_the_expiry_sweep(monkeypatch):
    from marvin.services.automation import approvals

    class _Query:
        def filter(self, *a):
            return self

        def limit(self, n):
            return self

        def all(self):
            return [SimpleNamespace(id=1), SimpleNamespace(id=2)]

    settled = []

    def settle(session, row, status, **kw):
        if row.id == 1:
            raise RuntimeError("resume broke")
        settled.append(row.id)

    monkeypatch.setattr(approvals, "settle", settle)
    session = SimpleNamespace(query=lambda model: _Query(), rollback=lambda: None)

    assert approvals.expire_due(session) == 1 and settled == [2]
