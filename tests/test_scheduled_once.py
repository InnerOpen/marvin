"""A one-off scheduled task runs once: after its run it is not due again."""

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from marvin.db.models.groups import Groups
from marvin.db.models.platform.scheduled_tasks import ScheduledTaskModel
from marvin.repos.all_repositories import get_repositories
from marvin.services.event_bus_service.event_bus_listener import ScheduledTaskListener
from marvin.services.event_bus_service.event_types import EventScheduledTaskData
from marvin.services.scheduled_tasks import TaskHandlerRegistry


@pytest.fixture
def workspace(db_session):
    gid = uuid.uuid4()
    group = Groups(session=db_session, name=f"once-{gid.hex[:8]}", slug=f"once-{gid.hex[:8]}")
    group.id = gid
    db_session.add(group)
    db_session.commit()
    yield gid

    from marvin.services.group.group_purge import purge_group_dependents

    db_session.rollback()
    db_session.query(ScheduledTaskModel).filter(ScheduledTaskModel.group_id == gid).delete()
    purge_group_dependents(db_session, gid)
    db_session.query(Groups).filter(Groups.id == gid).delete()
    db_session.commit()


def _once(db_session, gid, run_at: datetime):
    repo = get_repositories(db_session, group_id=gid).scheduled_tasks
    created = repo.create(
        {"name": "Once", "slug": "once", "schedule_type": "once", "schedule_config": {"run_at": run_at.isoformat()}, "task_type": "t"}
    )
    return db_session.get(ScheduledTaskModel, created.id)


def _run(monkeypatch, db_session, task, fails: bool = False) -> bool:
    """Run the task as the scheduler does; whether it is still due afterwards."""

    def execute(_task, _bus):
        if fails:
            raise ValueError("no")

    monkeypatch.setattr(TaskHandlerRegistry, "get_handler", lambda _type: SimpleNamespace(execute=execute))
    event = SimpleNamespace(document_data=EventScheduledTaskData.from_model(task), integration_id="scheduled_tasks")
    ScheduledTaskListener(task.group_id).publish_to_subscribers(event, ["scheduled_task_handler"])
    db_session.expire_all()
    repo = get_repositories(db_session, group_id=None).scheduled_tasks
    return task.id in {t.id for t in repo.get_due_tasks(datetime.now(UTC))}


@pytest.mark.parametrize("fails", [False, True], ids=["succeeds", "fails"])
def test_a_one_off_task_is_not_due_again_after_its_run(db_session, workspace, monkeypatch, fails):
    task = _once(db_session, workspace, datetime.now(UTC) - timedelta(minutes=1))

    assert _run(monkeypatch, db_session, task, fails) is False
    assert (task.next_run_at, task.last_status) == (None, "failed" if fails else "success")


def test_running_a_one_off_by_hand_before_its_time_keeps_the_scheduled_run(db_session, workspace, monkeypatch):
    task = _once(db_session, workspace, datetime.now(UTC) + timedelta(days=1))

    _run(monkeypatch, db_session, task)

    assert task.next_run_at is not None


@pytest.mark.parametrize("same_time_rewritten", [False, True], ids=["as stored", "another spelling"])
def test_saving_a_one_off_that_has_run_does_not_arm_it_again(db_session, workspace, monkeypatch, same_time_rewritten):
    """The task editor and a workflow save send the schedule every time."""
    run_at = (datetime.now(UTC) - timedelta(minutes=1)).replace(microsecond=0)
    task = _once(db_session, workspace, run_at)
    _run(monkeypatch, db_session, task)
    config = {"run_at": run_at.isoformat().replace("+00:00", "Z") if same_time_rewritten else run_at.isoformat()}

    repo = get_repositories(db_session, group_id=workspace).scheduled_tasks
    repo.update(task.id, {"name": "Renamed", "schedule_type": "once", "schedule_config": config})
    db_session.expire_all()

    assert (task.name, task.next_run_at) == ("Renamed", None)


def test_giving_a_one_off_a_new_time_arms_it(db_session, workspace, monkeypatch):
    task = _once(db_session, workspace, datetime.now(UTC) - timedelta(minutes=1))
    _run(monkeypatch, db_session, task)

    repo = get_repositories(db_session, group_id=workspace).scheduled_tasks
    repo.update(task.id, {"schedule_config": {"run_at": (datetime.now(UTC) + timedelta(days=1)).isoformat()}})
    db_session.expire_all()

    assert task.next_run_at is not None
