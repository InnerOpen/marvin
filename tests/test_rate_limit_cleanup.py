"""The daily prune deletes rate-limit counters nothing reads any more and keeps the recent ones."""

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from marvin.db.models.platform.submission_rate_limits import SubmissionRateLimits
from marvin.services.scheduled_tasks.handlers.maintenance import PruneRevokedTokensHandler


def test_the_daily_prune_drops_old_rate_limit_counters(db_session):
    subject = uuid.uuid4()
    for identifier, age in (("old", 40), ("recent", 1)):
        db_session.add(
            SubmissionRateLimits(
                session=db_session,
                subject_id=subject,
                identifier=identifier,
                window_start=datetime.now(UTC) - timedelta(days=age),
                submission_count=1,
            )
        )
    db_session.commit()

    PruneRevokedTokensHandler().execute(SimpleNamespace(group_id=None, task_config={}), None)

    db_session.expire_all()
    left = db_session.query(SubmissionRateLimits).filter(SubmissionRateLimits.subject_id == subject)
    assert [row.identifier for row in left] == ["recent"]
    left.delete(synchronize_session=False)
    db_session.commit()
