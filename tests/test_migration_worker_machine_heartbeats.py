"""The 4b9e2d7a6f10 data migration: the event-log rows a worker's check-in left once it carried its machine are removed, and only those.

Rows are built from the real event payload, so the JSON keys the migration reads are the ones Marvin stores.
"""

import uuid

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.encoders import jsonable_encoder

import marvin.db.migration_types as mt
from marvin.services.event_bus_service.event_types import EventEntryData, EventOperation
from tests._migrations import load_migration

mig = load_migration("4b9e2d7a6f10")


def _stored(entry_type: str, changed: list[str]) -> dict:
    document = EventEntryData(
        operation=EventOperation.update,
        entry_id=uuid.uuid4(),
        entry_title="t",
        entry_type=entry_type,
        workspace_id=uuid.uuid4(),
        changed_fields=changed,
    )
    return {"documentData": jsonable_encoder(document)}


def test_only_check_ins_that_carry_the_machine_are_deleted_across_batches(monkeypatch):
    engine = sa.create_engine("sqlite://")
    meta = sa.MetaData()
    events = sa.Table(
        "event_log",
        meta,
        sa.Column("id", mt.GUID(), primary_key=True),
        sa.Column("event_type", sa.String()),
        sa.Column("event_data", sa.JSON(), nullable=False),
    )
    meta.create_all(engine)

    doomed_kinds = [
        ("entry_updated", _stored("worker", ["data.last_seen", "data.machine"])),
        ("entry_updated", _stored("worker", ["data.machine"])),
    ]
    kept = {
        "worker went busy": ("entry_updated", _stored("worker", ["data.last_seen", "data.machine", "data.status"])),
        "a job done": ("entry_updated", _stored("worker", ["data.jobs_done", "data.machine"])),
        "worker renamed": ("entry_updated", _stored("worker", ["title"])),
        "a check-in without the machine": ("entry_updated", _stored("worker", ["data.last_seen"])),
        "another type": ("entry_updated", _stored("page", ["data.last_seen", "data.machine"])),
        "another event": ("worker_offline", _stored("worker", ["data.last_seen", "data.machine"])),
        "no payload": ("entry_updated", {}),
        "no changed fields": ("entry_updated", {"documentData": {"entryType": "worker"}}),
    }
    kept_ids = {uuid.uuid4(): row for row in kept.values()}
    rows = [*kept_ids.items(), *((uuid.uuid4(), doomed_kinds[n % 2]) for n in range(7))]

    with engine.begin() as conn:
        conn.execute(events.insert(), [{"id": i, "event_type": t, "event_data": d} for i, (t, d) in rows])
        monkeypatch.setattr(mig, "op", Operations(MigrationContext.configure(conn)))
        monkeypatch.setattr(mig, "_BATCH", 3)
        mig.upgrade()
        left = set(conn.execute(sa.select(events.c.id)).scalars())

    assert left == set(kept_ids)
