"""The admin scheduled-task routes announce a created, changed or deleted task, as the workspace routes do (audit B6-19)."""

import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from marvin.app import app
from marvin.core.dependencies import get_current_user
from marvin.db.models.users.roles import PlatformRole
from marvin.services.event_bus_service.event_bus_service import EventBusService
from marvin.services.event_bus_service.event_types import EventTypes

ADMIN_ID = uuid.uuid4()


@pytest.fixture
def admin(monkeypatch):
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=ADMIN_ID,
        group_id=None,
        admin=True,
        is_superuser=True,
        username="platform-admin",
        full_name="Platform Admin",
        platform_role=PlatformRole.SUPER_ADMIN,
    )
    sent = []
    real = EventBusService.dispatch

    def record(self, *args, **kwargs):
        sent.append(kwargs)
        return real(self, *args, **kwargs)

    monkeypatch.setattr(EventBusService, "dispatch", record)
    yield SimpleNamespace(client=TestClient(app), sent=sent)
    app.dependency_overrides.pop(get_current_user, None)


def _of(sent, event_type):
    return [e for e in sent if e["event_type"] == event_type]


def test_creating_changing_and_deleting_a_task_each_send_their_event(admin):
    made = admin.client.post(
        "/api/admin/scheduled-tasks",
        json={
            "name": f"events-{uuid.uuid4().hex[:6]}",
            "scheduleType": "interval",
            "scheduleConfig": {"interval_seconds": 3600},
            "taskType": "prune_scheduled_task_executions",
        },
    )
    assert made.status_code == 201, made.text
    task = made.json()
    try:
        assert admin.client.patch(f"/api/admin/scheduled-tasks/{task['id']}", json={"description": "changed"}).status_code == 200
    finally:
        assert admin.client.delete(f"/api/admin/scheduled-tasks/{task['id']}").status_code == 204

    for event_type in (EventTypes.scheduled_task_created, EventTypes.scheduled_task_updated, EventTypes.scheduled_task_deleted):
        [event] = _of(admin.sent, event_type)
        assert str(event["entity_id"]) == task["id"]
        assert event["user_id"] == ADMIN_ID, "the admin who did it is the actor"
        assert event["group_id"] is None, "a system task has no workspace"
