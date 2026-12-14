"""The statistics a scheduled webhook of type ``user`` or ``entries`` sends; ``generic`` has none (its payload is
its ``custom_payload``)."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import UUID4
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from marvin.db.models.groups.webhook_execution_logs import WebhookExecutionLogModel
from marvin.db.models.platform.entries import Entries
from marvin.db.models.users.workspace_members import WorkspaceMembers


def _since_last_run(session: Session, webhook_id: UUID4) -> datetime:
    """When the webhook last ran (24 hours ago when it never has), naive UTC."""
    last = session.execute(
        select(WebhookExecutionLogModel.executed_at)
        .where(WebhookExecutionLogModel.webhook_id == webhook_id)
        .order_by(WebhookExecutionLogModel.executed_at.desc())
        .limit(1)
    ).scalar()
    since = last if last else datetime.now(UTC) - timedelta(hours=24)
    return since.replace(tzinfo=None) if since.tzinfo else since


def _count(session: Session, model: type, *where) -> int:
    return session.execute(select(func.count()).select_from(model).where(*where)).scalar() or 0


def member_stats(session: Session, webhook_config: Any, group_id: UUID4) -> dict:
    since = _since_last_run(session, webhook_config.id)
    in_workspace = WorkspaceMembers.group_id == group_id
    return {
        "total_members": _count(session, WorkspaceMembers, in_workspace),
        "new_members_since_last_run": _count(session, WorkspaceMembers, in_workspace, WorkspaceMembers.created_at >= since),
    }


def entry_stats(session: Session, webhook_config: Any, group_id: UUID4) -> dict:
    since = _since_last_run(session, webhook_config.id)

    def entries(*where) -> int:  # entries in the Trash are not counted
        return _count(session, Entries, Entries.group_id == group_id, Entries.status != "trashed", *where)

    return {
        "total_entries": entries(),
        "published_entries": entries(Entries.status == "published"),
        "draft_entries": entries(Entries.status == "draft"),
        "new_entries_since_last_run": entries(Entries.created_at >= since),
        "published_since_last_run": entries(Entries.status == "published", Entries.published_at >= since),
    }


SCHEDULED_STATS: dict[str, Callable[[Session, Any, UUID4], dict]] = {"user": member_stats, "entries": entry_stats}
