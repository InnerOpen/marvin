"""A scheduled webhook fires every day at its time of day, from its first date on ("Daily Trigger Time" in the UI)."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from marvin.db.models.groups import Groups
from marvin.db.models.groups.webhooks import GroupWebhooksModel
from marvin.services.event_bus_service.event_bus_listener import WebhookEventListener
from marvin.services.event_bus_service.event_types import WebhookMode
from marvin.services.event_bus_service.publisher import WebhookPublisher
from marvin.services.scheduler.tasks import post_webhooks

NOON = datetime(2026, 5, 10, 12, 0, tzinfo=UTC)
MINUTE = timedelta(minutes=1)


@pytest.fixture
def workspace(db_session):
    gid = uuid.uuid4()
    group = Groups(session=db_session, name=f"daily-{gid.hex[:8]}", slug=f"daily-{gid.hex[:8]}")
    group.id = gid
    db_session.add(group)
    db_session.commit()
    yield gid

    db_session.rollback()
    db_session.query(GroupWebhooksModel).filter(GroupWebhooksModel.group_id == gid).delete()
    db_session.query(Groups).filter(Groups.id == gid).delete()
    db_session.commit()


def _hook(db_session, gid, scheduled: datetime, mode: WebhookMode = WebhookMode.generic) -> None:
    db_session.add(
        GroupWebhooksModel(
            session=db_session, group_id=gid, name=mode.value, url=f"https://x.test/{uuid.uuid4().hex}", enabled=True,
            webhook_type=mode, scheduled_time=scheduled,
        )
    )  # fmt: skip
    db_session.commit()


def _due(gid, start: datetime, end: datetime) -> list[str]:
    return [h.webhook_type.value for h in WebhookEventListener(gid).get_scheduled_webhooks(start, end)]


@pytest.mark.parametrize("first", [NOON, NOON - timedelta(days=1), NOON - timedelta(days=200)], ids=["first day", "next day", "months on"])
def test_it_fires_at_its_time_of_day_on_its_first_date_and_every_day_after(db_session, workspace, first):
    _hook(db_session, workspace, first)

    assert _due(workspace, NOON, NOON + MINUTE) == ["generic"]


def test_it_does_not_fire_at_another_time_or_before_its_first_date(db_session, workspace):
    _hook(db_session, workspace, NOON - timedelta(days=3))
    _hook(db_session, workspace, NOON + timedelta(days=3))

    assert _due(workspace, NOON + MINUTE, NOON + 2 * MINUTE) == []
    assert _due(workspace, NOON - MINUTE, NOON) == []  # the end of a window belongs to the next one


def test_a_window_across_midnight_finds_it(db_session, workspace):
    _hook(db_session, workspace, datetime(2026, 5, 1, 0, 0, tzinfo=UTC))

    assert _due(workspace, datetime(2026, 5, 9, 23, 59, tzinfo=UTC), datetime(2026, 5, 10, 0, 1, tzinfo=UTC)) == ["generic"]


def test_a_webhook_switched_to_events_or_workflows_keeps_no_schedule(db_session, workspace):
    _hook(db_session, workspace, NOON, WebhookMode.event_driven)
    _hook(db_session, workspace, NOON, WebhookMode.workflow)

    assert _due(workspace, NOON, NOON + MINUTE) == []


def test_a_rerun_of_one_workspace_leaves_the_schedulers_cursor(workspace, monkeypatch):
    saved = []
    monkeypatch.setattr(post_webhooks, "_save_last_ran", saved.append)

    post_webhooks.post_group_webhooks(start_dt=NOON, group_id=workspace)

    assert saved == []


STATS = {
    WebhookMode.generic: None,
    WebhookMode.user: {"total_members": 0, "new_members_since_last_run": 0},
    WebhookMode.entries: {
        "total_entries": 0,
        "published_entries": 0,
        "draft_entries": 0,
        "new_entries_since_last_run": 0,
        "published_since_last_run": 0,
    },
}


@pytest.mark.parametrize("mode", STATS, ids=lambda mode: mode.value)
def test_a_scheduled_send_carries_the_stats_of_its_type(db_session, workspace, monkeypatch, mode):
    sent = []
    monkeypatch.setattr(WebhookPublisher, "publish", lambda self, event, urls, **kwargs: sent.append(kwargs["payload_override"]))
    _hook(db_session, workspace, NOON, mode)

    post_webhooks.post_group_webhooks(start_dt=NOON, group_id=workspace)

    (payload,) = sent
    assert payload["webhookType"] == mode.value
    assert payload["workspaceId"] == str(workspace)
    assert payload.get("documentData") == STATS[mode]
