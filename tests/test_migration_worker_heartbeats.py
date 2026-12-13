"""The d7d1512b87a5 data migration: the event-log rows worker check-ins left behind are removed, and only those.

Rows are built from the real event payload, so the JSON keys the migration reads are the ones Marvin stores.
"""

import importlib.util
import uuid
from pathlib import Path

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.encoders import jsonable_encoder

import marvin.db.migration_types as mt
from marvin.services.event_bus_service.event_types import EventEntryData, EventOperation

_PATH = next((Path(__file__).resolve().parents[1] / "src" / "marvin" / "alembic" / "versions").glob("*_d7d1512b87a5_*.py"))
_spec = importlib.util.spec_from_file_location("drop_worker_heartbeats", _PATH)
mig = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mig)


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


def test_only_heartbeat_rows_are_deleted_across_batches(monkeypatch):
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

    heartbeat = ("entry_updated", _stored("worker", ["data.last_seen"]))
    kept = {
        "worker went busy": ("entry_updated", _stored("worker", ["data.last_seen", "data.status"])),
        "worker renamed": ("entry_updated", _stored("worker", ["title"])),
        "another type": ("entry_updated", _stored("page", ["data.last_seen"])),
        "another event": ("worker_offline", _stored("worker", ["data.last_seen"])),
        "no payload": ("entry_updated", {}),
    }
    kept_ids = {uuid.uuid4(): row for row in kept.values()}
    rows = [*kept_ids.items(), *((uuid.uuid4(), heartbeat) for _ in range(5))]

    with engine.begin() as conn:
        conn.execute(events.insert(), [{"id": i, "event_type": t, "event_data": d} for i, (t, d) in rows])
        monkeypatch.setattr(mig, "op", Operations(MigrationContext.configure(conn)))
        monkeypatch.setattr(mig, "_BATCH", 2)
        mig.upgrade()
        left = set(conn.execute(sa.select(events.c.id)).scalars())

    assert left == set(kept_ids)
