"""drop worker heartbeat event log rows

Revision ID: d7d1512b87a5
Revises: 9d3b1c7e5a42
Create Date: 2026-12-13 12:20:38.054826

Data only. Before a worker's check-in stopped sending events, each one left an ``entry_updated`` row in the event log
(about one a minute per worker). This deletes exactly those: ``entry_updated`` of a ``worker`` entry whose only changed
field was ``data.last_seen``. Any row that also records another change is kept. It cannot be undone.
"""

import logging
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import marvin.db.migration_types

# revision identifiers, used by Alembic.
revision: str = "d7d1512b87a5"
down_revision: str | None = "9d3b1c7e5a42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_log = logging.getLogger("alembic.runtime.migration")
_BATCH = 1000
_HEARTBEAT_ONLY = ["data.last_seen"]

_events = sa.table(
    "event_log",
    sa.column("id", marvin.db.migration_types.GUID()),
    sa.column("event_type", sa.String()),
    sa.column("event_data", sa.JSON()),
)


def is_heartbeat(event_data) -> bool:
    document = (event_data or {}).get("documentData") or {}
    return document.get("entryType") == "worker" and document.get("changedFields") == _HEARTBEAT_ONLY


def upgrade() -> None:
    conn = op.get_bind()
    # The text match only narrows what is read; is_heartbeat decides what goes.
    candidates = (
        sa.select(_events.c.id, _events.c.event_data)
        .where(_events.c.event_type == "entry_updated", sa.cast(_events.c.event_data, sa.Text).like("%data.last_seen%"))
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
        doomed = [row.id for row in rows if is_heartbeat(row.event_data)]
        if doomed:
            conn.execute(sa.delete(_events).where(_events.c.id.in_(doomed)))
            deleted += len(doomed)
    _log.info("Removed %d worker heartbeat rows from the event log", deleted)


def downgrade() -> None:
    """The deleted rows are gone; there is nothing to restore."""
