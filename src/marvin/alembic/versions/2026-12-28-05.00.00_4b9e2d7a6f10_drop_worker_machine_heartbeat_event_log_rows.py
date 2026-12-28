"""drop worker check-in event log rows that carry the machine

Revision ID: 4b9e2d7a6f10
Revises: c3a8f1d27b95
Create Date: 2026-12-28 05:00:00.000000

Data only. From the day a worker's check-in began to carry its machine (load, memory, disk: different every minute) until the check-in
filter learned about it, each check-in left an ``entry_updated`` row in the event log (about one a minute per worker). This deletes exactly
those: ``entry_updated`` of a ``worker`` entry whose changed fields were only ``data.last_seen`` and/or ``data.machine``, with ``data.machine``
among them. Any row that also records another change (its status, a job done, a rename) is kept. It cannot be undone.
"""

import logging
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import marvin.db.migration_types

# revision identifiers, used by Alembic.
revision: str = "4b9e2d7a6f10"
down_revision: str | None = "c3a8f1d27b95"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_log = logging.getLogger("alembic.runtime.migration")
_BATCH = 1000
_CHECK_IN = {"data.last_seen", "data.machine"}

_events = sa.table(
    "event_log",
    sa.column("id", marvin.db.migration_types.GUID()),
    sa.column("event_type", sa.String()),
    sa.column("event_data", sa.JSON()),
)


def is_check_in(event_data) -> bool:
    document = (event_data or {}).get("documentData") or {}
    changed = document.get("changedFields")
    return document.get("entryType") == "worker" and isinstance(changed, list) and "data.machine" in changed and set(changed) <= _CHECK_IN


def upgrade() -> None:
    conn = op.get_bind()
    # The text match only narrows what is read; is_check_in decides what goes.
    candidates = (
        sa.select(_events.c.id, _events.c.event_data)
        .where(_events.c.event_type == "entry_updated", sa.cast(_events.c.event_data, sa.Text).like("%data.machine%"))
        .order_by(_events.c.id)
        .limit(_BATCH)
    )
    deleted, last_id = 0, None
    while True:
        query = candidates if last_id is None else candidates.where(_events.c.id > last_id)
        rows = conn.execute(query).all()
        if not rows:
            break
        last_id = rows[-1].id
        doomed = [row.id for row in rows if is_check_in(row.event_data)]
        if doomed:
            conn.execute(sa.delete(_events).where(_events.c.id.in_(doomed)))
            deleted += len(doomed)
    _log.info("Removed %d worker check-in rows from the event log", deleted)


def downgrade() -> None:
    """The deleted rows are gone; there is nothing to restore."""
