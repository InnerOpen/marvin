"""Small helpers over AI execution rows shared by the controller, the tools and the authoring service."""

from __future__ import annotations

import time
from datetime import UTC, datetime

PARENT_KEY = "parent_execution_id"


def parent_meta(parent_execution_id: str | None) -> dict | None:
    """`metadata_json` for a row spawned by an agent run — None when there is no parent (a direct call)."""
    return {PARENT_KEY: str(parent_execution_id)} if parent_execution_id else None


def link_child_execution(session, execution_id, parent_execution_id: str | None) -> None:
    """Stamp `parent_execution_id` on an existing row (an AI operation the agent loop ran). No-op without a parent."""
    if not parent_execution_id or not execution_id:
        return
    from marvin.db.models.groups.ai_executions import AIExecutionModel

    row = session.get(AIExecutionModel, execution_id)
    if row is None:
        return
    row.metadata_json = {**(row.metadata_json or {}), PARENT_KEY: str(parent_execution_id)}
    session.commit()


# ── What every run records, whichever path ran the model ───────────────


def logging_policy(session, group_id) -> tuple[bool, bool]:
    """(log_inputs, log_outputs) from the workspace's ``logging_config``: inputs off, outputs on by default."""
    from marvin.db.models.groups.ai_settings import WorkspaceAISettingsModel

    row = session.query(WorkspaceAISettingsModel).filter_by(group_id=group_id).first()
    cfg = (row.logging_config if row else None) or {}
    return bool(cfg.get("log_inputs", False)), bool(cfg.get("log_outputs", True))


def record_usage(execution, provider_type: str, model: str, *completions) -> None:
    """Sum the tokens of every model call made for this run onto the row, and price them."""
    from marvin.services.ai.pricing import cost_of

    for field in ("prompt_tokens", "completion_tokens", "total_tokens", "cached_prompt_tokens", "cache_write_tokens"):
        setattr(execution, field, sum(int(getattr(c, field, 0) or 0) for c in completions))
    execution.estimated_cost_usd = cost_of(provider_type, model, execution)


def record_success(execution, provider_type: str, model: str, started: float, *completions) -> None:
    """Mark the row completed: how long it took since `started` (``time.monotonic()``), the tokens of every model call
    and their price. The caller adds its output and commits."""
    execution.status = "completed"
    execution.completed_at = datetime.now(UTC)
    execution.duration_ms = int((time.monotonic() - started) * 1000)
    record_usage(execution, provider_type, model, *completions)


def record_failure(session, execution, message: str, started: float) -> None:
    """Close the row as failed. Rolls back first: the error may be the session's own (a refused write)."""
    session.rollback()
    execution.status = "failed"
    execution.error_message = message[:2000]
    execution.completed_at = datetime.now(UTC)
    execution.duration_ms = int((time.monotonic() - started) * 1000)
    session.commit()


def announce_crossing(session, group_id, execution_cost: float | None, *, user_id=None, source: str = "ai_operations") -> None:
    """Emit the monthly budget warning or limit event when this run's cost crossed the line (runs outside a route)."""
    from marvin.services.ai import budget

    if execution_cost and (crossing := budget.crossing_after(session, group_id, execution_cost)):
        budget.emit_crossing(group_id, crossing, user_id=user_id, source=source)


# ── Who sees which runs ────────────────────────────────────────────────
# Workspace OWNERs/ADMINs (and platform super admins) see every run in the workspace; other members see
# only the runs they triggered. A run with no user (system, workflow or scheduled) is admin-only.


def sees_every_run(user, role: int) -> bool:
    """True for a workspace OWNER/ADMIN (`role` is the caller's numeric workspace role) or a platform super admin."""
    from marvin.db.models.users.roles import PlatformRole

    from .operations.base import ROLE_ADMIN

    return role >= ROLE_ADMIN or getattr(user, "platform_role", None) == PlatformRole.SUPER_ADMIN


def visible_runs(query, *, sees_all: bool, user_id):
    """Narrow an AIExecutionModel query to the runs the caller may see."""
    import sqlalchemy as sa

    from marvin.db.models.groups.ai_executions import AIExecutionModel

    if sees_all:
        return query
    if user_id is None:
        return query.filter(sa.false())
    return query.filter(AIExecutionModel.triggered_by == user_id)


def may_see_run(row, *, sees_all: bool, user_id) -> bool:
    """Whether the caller may see this execution row (the single-row form of `visible_runs`)."""
    if sees_all:
        return True
    return user_id is not None and row.triggered_by is not None and str(row.triggered_by) == str(user_id)


# ── The event log's AI-run events follow the same rule ─────────────────
# An AI run's events (completed/failed, and the approval events, which carry the paused tool calls'
# arguments) are the caller's own below ADMIN: a member sees them only where they are the event's
# user. Events with no user are admin-only. Every other event is visible to every member as before.

AI_RUN_EVENT_TYPES = frozenset({"ai_operation_executed", "ai_operation_failed", "approval_requested", "approval_granted", "approval_rejected"})


def user_sees_every_run(user, group_id) -> bool:
    """`sees_every_run` for a caller whose numeric role isn't to hand: OWNER/ADMIN in `group_id` or a
    platform super admin."""
    from marvin.db.models.users.roles import WORKSPACE_ROLE_HIERARCHY

    role = user.get_workspace_role(group_id) if hasattr(user, "get_workspace_role") else None
    return sees_every_run(user, WORKSPACE_ROLE_HIERARCHY.get(role, 0))


def visible_events_clause(*, sees_all: bool, user_id):
    """A WHERE condition on EventLogModel for what the caller may see, or None when they see everything."""
    import sqlalchemy as sa

    from marvin.db.models.platform.event_log import EventLogModel

    if sees_all:
        return None
    not_a_run = EventLogModel.event_type.notin_(AI_RUN_EVENT_TYPES)
    if user_id is None:
        return not_a_run
    return sa.or_(not_a_run, EventLogModel.user_id == user_id)


def may_see_event(event, *, sees_all: bool, user_id) -> bool:
    """The single-event form of `visible_events_clause`."""
    if sees_all or event.event_type not in AI_RUN_EVENT_TYPES:
        return True
    return user_id is not None and event.user_id is not None and str(event.user_id) == str(user_id)
