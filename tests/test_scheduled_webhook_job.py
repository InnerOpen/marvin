"""The minutely scheduled-webhook job (services/scheduler/tasks/post_webhooks.py) and the window query it relies on
(WebhookEventListener.get_scheduled_webhooks). The outbound send is replaced; nothing leaves the process.
"""

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from marvin.db.models.groups import Groups
from marvin.db.models.groups.webhooks import GroupWebhooksModel
from marvin.services.event_bus_service.event_bus_listener import WebhookEventListener
from marvin.services.event_bus_service.event_bus_service import EventBusService
from marvin.services.event_bus_service.publisher import WebhookPublisher
from marvin.services.group.group_purge import purge_group_dependents
from marvin.services.scheduler.tasks import post_webhooks


@pytest.fixture
def workspaces(db_session):
    """Two workspaces with no webhooks yet; `add` puts a scheduled one in either."""
    groups = []
    for key in ("a", "b"):
        name = f"sw-{key}-{uuid.uuid4().hex[:8]}"
        group = Groups(session=db_session, name=name, slug=name)
        db_session.add(group)
        groups.append(group)
    db_session.commit()
    ids = [g.id for g in groups]

    def add(group_id, at: datetime, *, enabled: bool = True) -> str:
        url = f"https://example.com/hook/{uuid.uuid4().hex}"
        db_session.add(GroupWebhooksModel(session=db_session, group_id=group_id, name="hook", url=url, enabled=enabled, scheduled_time=at))
        db_session.commit()
        return url

    yield SimpleNamespace(a=ids[0], b=ids[1], add=add)

    db_session.rollback()
    for group_id in ids:
        purge_group_dependents(db_session, group_id)
    db_session.query(Groups).filter(Groups.id.in_(ids)).delete(synchronize_session=False)
    db_session.commit()


@pytest.fixture
def sent(monkeypatch) -> list[tuple[str, dict]]:
    """Every outbound webhook request the job would make, as (url, publish kwargs)."""
    calls: list[tuple[str, dict]] = []
    monkeypatch.setattr(WebhookPublisher, "publish", lambda self, event, urls, **kwargs: calls.extend((str(u), kwargs) for u in urls))
    return calls


@pytest.fixture(autouse=True)
def state_file(tmp_path, monkeypatch):
    """The job's "last ran" file, away from the data directory (which parallel workers share)."""
    path = tmp_path / "scheduler_state.json"
    monkeypatch.setattr(post_webhooks, "_get_state_file_path", lambda: path)
    return path


@pytest.fixture
def only_these_workspaces(monkeypatch, workspaces):
    """An all-workspaces run dispatches to these two only, so it writes no events for other tests' leftover rows."""
    seen: list = []
    dispatch = EventBusService.dispatch

    def scoped(self, *args, **kwargs):
        if kwargs["group_id"] in (workspaces.a, workspaces.b):
            seen.append(kwargs["group_id"])
            dispatch(self, *args, **kwargs)

    monkeypatch.setattr(EventBusService, "dispatch", scoped)
    return seen


def _urls(sent) -> list[str]:
    return [url for url, _kwargs in sent]


def test_only_due_enabled_webhooks_of_the_workspace_are_sent(workspaces, sent):
    now = datetime.now(UTC)
    due = workspaces.add(workspaces.a, now - timedelta(minutes=2))
    workspaces.add(workspaces.a, now - timedelta(hours=2))  # before the window
    workspaces.add(workspaces.a, now + timedelta(hours=1))  # not yet
    workspaces.add(workspaces.a, now - timedelta(minutes=2), enabled=False)
    workspaces.add(workspaces.b, now - timedelta(minutes=2))  # another workspace

    post_webhooks.post_group_webhooks(start_dt=now - timedelta(minutes=10), group_id=workspaces.a)

    assert _urls(sent) == [due]
    kwargs = sent[0][1]
    assert kwargs["method"] == "POST" and kwargs["group_id"] == workspaces.a
    assert kwargs["payload_override"]["workspaceId"] == str(workspaces.a)


def test_the_window_includes_its_start_and_excludes_its_end(workspaces, db_session):
    start = datetime(2030, 1, 1, 12, 0, tzinfo=UTC)
    end = start + timedelta(minutes=1)
    at_start = workspaces.add(workspaces.a, start)
    workspaces.add(workspaces.a, end)

    found = WebhookEventListener(workspaces.a).get_scheduled_webhooks(start, end)

    assert [str(w.url) for w in found] == [at_start]


def test_consecutive_runs_send_a_due_webhook_once(workspaces, sent, state_file, only_these_workspaces):
    now = datetime.now(UTC)
    post_webhooks._save_last_ran(now - timedelta(minutes=5))
    due_a = workspaces.add(workspaces.a, now - timedelta(minutes=2))
    due_b = workspaces.add(workspaces.b, now - timedelta(minutes=2))

    post_webhooks.post_group_webhooks()
    post_webhooks.post_group_webhooks()

    assert sorted(_urls(sent)) == sorted([due_a, due_b])
    assert post_webhooks._load_last_ran() > now
    assert only_these_workspaces.count(workspaces.a) == 2  # it did run twice


def test_a_first_run_with_no_state_sends_nothing_old(workspaces, sent, state_file, only_these_workspaces):
    workspaces.add(workspaces.a, datetime.now(UTC) - timedelta(minutes=2))
    assert not state_file.exists()

    post_webhooks.post_group_webhooks()

    assert sent == [] and state_file.exists()


# Not strict: fix/audit-dataloss fixes this, and a strict marker would turn CI red the moment both are merged.
# Drop the marker once that lands.
@pytest.mark.xfail(
    strict=False,
    reason="Bug: a one-workspace run (GET /groups/webhooks/rerun) saves the shared last_ran, so other workspaces' "
    "webhooks that fell due since the previous minutely run are never sent",
)
def test_rerunning_one_workspace_does_not_skip_anothers_due_webhook(workspaces, sent, only_these_workspaces):
    now = datetime.now(UTC)
    post_webhooks._save_last_ran(now - timedelta(minutes=5))
    due_b = workspaces.add(workspaces.b, now - timedelta(minutes=2))

    post_webhooks.post_group_webhooks(start_dt=now - timedelta(hours=1), group_id=workspaces.a)  # a rerun in A
    post_webhooks.post_group_webhooks()  # the next minutely run

    assert due_b in _urls(sent)
