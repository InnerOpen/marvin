"""A worker's heartbeat may carry keys its record type does not list (the `machine` object: CPU, load, memory, disk): Marvin keeps them,
through the first write and through the merge the worker makes every minute (a PATCH replaces dataJson, so it reads the rest and sends it back).

The Workers page reads those keys, and a worker must never be refused for adding one: a 422 on the heartbeat would take it offline."""

import uuid
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from sqlalchemy import select

from marvin.db.models.platform.event_log import EventLogModel
from marvin.db.models.users.users import Users
from marvin.db.models.users.workspace_members import WorkspaceMembers
from tests._no_workspace import _client, _group, _join, _user

MACHINE = {
    "hostname": "lowburn-desktop",
    "cpus": 4,
    "load1": 0.42,
    "mem_total_mb": 16000,
    "mem_used_mb": 5100,
    "disk_free_gb": 94.0,
    "os": "Linux 6.6",
}


@pytest.fixture
def ws(db_session):
    marker = uuid.uuid4().hex[:8]
    group = _group(db_session, f"Workers-{marker}")
    person = _user(db_session, f"{marker}-w", home=group.id, active=group.id)
    _join(db_session, person, group, "EDITOR")
    admin = _user(db_session, f"{marker}-o", home=group.id, active=group.id)
    _join(db_session, admin, group, "OWNER")
    db_session.commit()
    owner = _client(admin)
    applied = owner.post("/api/groups/blueprints/apply?source=core", json={"slugs": ["job", "job-kind", "worker"]})
    assert applied.status_code == 200, applied.text
    types = {t["slug"]: t["id"] for t in owner.get("/api/platform/entry-types").json()}
    yield SimpleNamespace(group=group, worker=_client(person), type_id=types["worker"])
    from marvin.services.group.group_purge import purge_group_dependents

    db_session.rollback()
    ids = db_session.execute(select(Users.id).where(Users.username.like(f"nw-{marker}%"))).scalars().all()
    db_session.execute(sa.delete(EventLogModel).where(EventLogModel.user_id.in_(ids)))
    db_session.execute(sa.delete(WorkspaceMembers).where(WorkspaceMembers.user_id.in_(ids)))
    db_session.commit()
    purge_group_dependents(db_session, group.id)
    db_session.commit()


def _beat(extra: dict | None = None) -> dict:
    return {"role": "runner", "host": "lowburnstudio-voice", "status": "idle", "last_seen": "2026-12-26T19:00:00+00:00", **(extra or {})}


def test_a_heartbeat_with_a_machine_object_is_kept(ws):
    made = ws.worker.post(
        "/api/platform/entries",
        json={"entryTypeId": ws.type_id, "title": "Runner", "slug": "worker-runner-x", "status": "draft", "dataJson": _beat({"machine": MACHINE})},
    )
    assert made.status_code in (200, 201), made.text
    assert made.json()["dataJson"]["machine"] == MACHINE
    assert ws.worker.get(f"/api/platform/entries/{made.json()['id']}").json()["dataJson"]["machine"] == MACHINE


def test_the_minutely_merge_keeps_it_and_takes_the_new_numbers(ws):
    made = ws.worker.post(
        "/api/platform/entries",
        json={"entryTypeId": ws.type_id, "title": "Runner", "slug": "worker-runner-y", "status": "draft", "dataJson": _beat({"machine": MACHINE})},
    ).json()
    # the worker reads the record, merges its changes and PATCHes the whole dataJson back
    newer = {**made["dataJson"], "last_seen": "2026-12-26T19:01:00+00:00", "machine": {**MACHINE, "load1": 1.5}, "an_unlisted_key": "kept"}
    patched = ws.worker.patch(f"/api/platform/entries/{made['id']}", json={"dataJson": newer})
    assert patched.status_code == 200, patched.text
    data = patched.json()["dataJson"]
    assert data["machine"]["load1"] == 1.5 and data["machine"]["hostname"] == "lowburn-desktop"
    assert data["an_unlisted_key"] == "kept"
