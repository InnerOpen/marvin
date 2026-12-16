"""One run at a time per entry: the turn a workflow run takes, and gives back, on the entry it works on."""

from contextlib import contextmanager
from datetime import UTC, datetime
from time import monotonic, sleep
from uuid import uuid4

from marvin.core.root_logger import get_logger

_logger = get_logger(__name__)

# One workflow running on one entry at a time (db/models/groups/workflow_entry_locks.py).
TURN_LEASE_SECONDS = 300  # longest a run holds an entry before another may take it over (a crashed worker)
TURN_WAIT_SECONDS = 120  # longest a run waits for its turn; then it goes ahead and says so in the log
TURN_POLL_SECONDS = 0.5


def _take_turn(session, automation_id, entry_id, holder: str) -> bool:
    """Hold the (workflow, entry) turn if it is free or its lease ran out. Commits."""
    from datetime import timedelta

    from sqlalchemy import update

    from marvin.db.models.groups.workflow_entry_locks import WorkflowEntryLockModel as Lock

    now = datetime.now(UTC)
    lease = now + timedelta(seconds=TURN_LEASE_SECONDS)
    mine = (Lock.automation_id == automation_id) & (Lock.entry_id == entry_id)
    expired = session.execute(update(Lock).where(mine, Lock.lease_until < now).values(holder=holder, lease_until=lease)).rowcount
    if not expired:
        dialect = session.get_bind().dialect.name
        if dialect == "postgresql":
            from sqlalchemy.dialects.postgresql import insert
        else:
            from sqlalchemy.dialects.sqlite import insert
        row = {"id": uuid4(), "automation_id": automation_id, "entry_id": entry_id, "holder": holder, "lease_until": lease}
        claim = insert(Lock).values(**row, created_at=now, update_at=now).on_conflict_do_nothing(index_elements=["automation_id", "entry_id"])
        expired = session.execute(claim).rowcount
    session.commit()
    return bool(expired)


@contextmanager
def _entry_turn(session, automation, entry_id, *, dry_run: bool = False, logger=None):
    """Run this workflow on this entry only when no other run of it is — a retry and a fresh run, or the same event
    handled twice, would both act on the entry as they first read it. Yields whether it had to wait: then the caller
    reads the entry again (the other run may have changed it, or made what this one was about to make)."""
    automation_id = getattr(automation, "id", None)
    if dry_run or automation_id is None or not entry_id:
        yield False
        return
    holder = uuid4().hex
    deadline = monotonic() + TURN_WAIT_SECONDS
    waited = False
    try:
        held = _take_turn(session, automation_id, entry_id, holder)
        while not held and monotonic() < deadline:
            waited = True
            sleep(TURN_POLL_SECONDS)  # looked up here, so a test can stand in for the wait without touching time.sleep
            held = _take_turn(session, automation_id, entry_id, holder)
    except Exception as e:  # noqa: BLE001 — the turn guards against a race; it never stops a run
        rollback = getattr(session, "rollback", None)
        if rollback:
            rollback()
        if logger:
            logger.warning("workflow '%s': couldn't take its turn on entry %s (%s); going ahead", getattr(automation, "slug", "?"), entry_id, e)
        yield waited
        return
    if not held and logger:
        logger.warning("workflow '%s' waited %ss for entry %s and goes ahead anyway", getattr(automation, "slug", "?"), TURN_WAIT_SECONDS, entry_id)
    try:
        yield waited
    finally:
        if held:
            from marvin.db.models.groups.workflow_entry_locks import WorkflowEntryLockModel as Lock

            try:
                session.query(Lock).filter(Lock.automation_id == automation_id, Lock.entry_id == entry_id, Lock.holder == holder).delete(
                    synchronize_session=False
                )
                session.commit()
            except Exception:  # noqa: BLE001 — the lease runs out on its own
                session.rollback()
                (logger or _logger).warning(
                    "workflow '%s': couldn't give back its turn on entry %s; the next run waits up to %ss for the lease to lapse",
                    getattr(automation, "slug", "?"),
                    entry_id,
                    TURN_WAIT_SECONDS,
                    exc_info=True,
                )
