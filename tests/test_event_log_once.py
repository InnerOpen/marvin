"""The Event Log records a change once: an event marked as covered by another type is dispatched to everything that
reacts but not written, unless the workspace doesn't record the covering type."""

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from marvin.schemas.platform import EntryUpdate
from marvin.services.entries import EntryService
from marvin.services.event_bus_service.event_bus_listener import AuditLogListener, ScheduledTaskListener
from marvin.services.events import audit_settings
from marvin.services.scheduled_tasks import blips


def _listener() -> AuditLogListener:
    listener = AuditLogListener.__new__(AuditLogListener)
    listener.group_id = uuid.uuid4()
    return listener


def _event(event_type: str, covered_by=()):
    return SimpleNamespace(event_type=SimpleNamespace(name=event_type), covered_by=covered_by)


@pytest.mark.parametrize(
    "covered_by, recorded_types, is_written",
    [
        ((), {"entry_updated"}, True),
        (("job_done",), {"entry_updated", "job_done"}, False),
        (("job_done",), {"entry_updated"}, True),  # the covering type is switched off: keep this one
    ],
)
def test_a_covered_event_is_skipped_only_when_its_cover_is_recorded(monkeypatch, covered_by, recorded_types, is_written):
    monkeypatch.setattr(audit_settings, "is_audited", lambda _group, name: name in recorded_types)
    assert bool(_listener().get_subscribers(_event("entry_updated", covered_by))) is is_written


def _service(slug: str, status: str, data: dict):
    state = {"id": uuid.uuid4(), "title": "T", "status": status, "group_id": uuid.uuid4(), "created_by": None, "entry_type_id": "T"}
    state["data_json"] = data
    snap = lambda: SimpleNamespace(**{**state, "data_json": dict(state["data_json"])})  # noqa: E731

    def update(_id, new):
        state.update(new.model_dump(exclude_unset=True))
        return snap()

    repos = SimpleNamespace(
        entries=SimpleNamespace(get_one=lambda _id: snap(), update=update),
        entry_types=SimpleNamespace(get_one=lambda _id: SimpleNamespace(slug=slug)),
        groups=SimpleNamespace(get_one=lambda _id: SimpleNamespace(name="W")),
        users=SimpleNamespace(get_one=lambda _id: None),
    )
    sent = []
    bus = SimpleNamespace(dispatch=lambda *, event_type, covered_by=(), **_: sent.append((event_type.name, covered_by)))
    svc = EntryService.__new__(EntryService)
    svc.repos, svc.group_id, svc.actor_id, svc.integration_id, svc._event_bus, svc.session = repos, "G", None, None, bus, SimpleNamespace()
    svc._sync_linked_fields = lambda e, **_: e
    return svc, sent, state["id"]


def test_entry_updated_is_marked_as_covered_by_the_specific_events_of_the_same_change():
    svc, sent, entry_id = _service("job", "draft", {"status": "running"})
    svc.update(entry_id, EntryUpdate(data_json={"status": "done"}))
    assert sent == [("entry_updated", ("job_done",)), ("job_done", ())]


def test_a_publish_covers_its_entry_updated():
    svc, sent, entry_id = _service("page", "draft", {})
    svc._gate_publish = lambda *_: None
    svc._publish_playbook_change = lambda *_: None
    svc.update(entry_id, EntryUpdate(status="published"))
    assert sent[0] == ("entry_updated", ("entry_published",))


def test_an_ordinary_edit_is_covered_by_nothing():
    svc, sent, entry_id = _service("page", "draft", {"body": "a"})
    svc.update(entry_id, EntryUpdate(data_json={"body": "b"}))
    assert sent == [("entry_updated", ())]


@pytest.mark.parametrize(
    "failures_before, last_run_ago, started_by, is_logged",
    [
        (0, timedelta(minutes=5), "scheduled_tasks", True),  # starts failing
        (3, timedelta(minutes=5), "scheduled_tasks", False),  # still failing, minutes later
        (1, timedelta(days=30), "scheduled_tasks", True),  # a monthly task failing again is news
        (3, timedelta(minutes=5), "scheduled_task_controller", True),  # someone ran it by hand
    ],
)
def test_a_task_that_keeps_failing_is_logged_when_it_starts(monkeypatch, failures_before, last_run_ago, started_by, is_logged):
    monkeypatch.setattr(blips, "defer_alert", lambda *_: False)
    now = datetime.now(UTC)
    task = SimpleNamespace(
        id=uuid.uuid4(), group_id=uuid.uuid4(), name="Poll", failure_count=failures_before, last_run_at=now - last_run_ago,
        schedule_type="interval", schedule_config={"interval_seconds": 300},
    )  # fmt: skip
    nothing = lambda **_: None  # noqa: E731
    repos = SimpleNamespace(
        session=None,
        scheduled_task_executions=SimpleNamespace(log_execution=nothing),
        scheduled_tasks=SimpleNamespace(update_execution_state=nothing, _compute_next_run=lambda *_: None),
    )
    sent = []
    bus = SimpleNamespace(dispatch=lambda **kw: sent.append(kw))
    listener = ScheduledTaskListener.__new__(ScheduledTaskListener)

    listener._handle_task_failure(repos, task, now, "boom", None, bus, SimpleNamespace(integration_id=started_by, document_data=None))

    assert [e["event_type"].name for e in sent] == ["scheduled_task_failed"]  # always dispatched, so alerts still work
    assert sent[0]["covered_by"] == (() if is_logged else ("scheduled_task_failed",))
