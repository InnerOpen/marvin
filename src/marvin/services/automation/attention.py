"""What in Automation needs a person's look, and the one summary the dashboard and Settings read.

Each kind of automation item (workflows, incoming webhooks, scheduled tasks, outgoing webhooks) has its own rules for "needs a look". A kind
plugs into the summary by registering a counter and the page that lists it — see ``register`` at the bottom. The summary adds them up and names
the first page with something flagged, so the dashboard line can link straight to it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import sqlalchemy as sa

from marvin.core.root_logger import get_logger
from marvin.db.models.groups.automation_executions import AutomationExecutionModel as Run
from marvin.db.models.groups.automations import WorkspaceAutomationModel
from marvin.db.models.groups.incoming_webhooks import WorkspaceIncomingWebhookModel
from marvin.db.models.groups.integrations import IntegrationModel
from marvin.db.models.platform.scheduled_tasks import ScheduledTaskModel

logger = get_logger(__name__)

# Why a workflow is flagged (the API's `attention` field; the page words them).
LAST_RUN_FAILED = "last_run_failed"
OFF_WHILE_INTEGRATION_ON = "off_while_integration_on"


def workflow_reason(*, enabled: bool, last_status: str | None, handled: bool, integration_id: Any, integration_enabled: bool | None) -> str | None:
    """Why a workflow needs a look, or None.

    Its last run failed or partly failed, unless an integration's error policy handled it. Or an integration installed it and it is off while
    that integration is on (a workflow that integration's removal left behind has no integration id, so it never matches; nor does one a person made).
    """
    if last_status in ("failed", "partial") and not handled:
        return LAST_RUN_FAILED
    if not enabled and integration_id is not None and integration_enabled:
        return OFF_WHILE_INTEGRATION_ON
    return None


FAILURE_WINDOW_DAYS = 7
"""The window the dashboard's "workflow runs failed" count uses; each workflow's own count uses the same, so they add up."""


def workflow_rows(session, group_id, *, now=None) -> list[tuple[WorkspaceAutomationModel, Any, str | None, str | None, int]]:
    """``(workflow, last run started, last run status, attention reason, runs failed in the last FAILURE_WINDOW_DAYS)`` for every
    workflow of the workspace, by name — in one query. The failed count is the dashboard's (failed or partial, by start time)."""
    from datetime import UTC, datetime, timedelta

    from marvin.services.dashboard import RUN_FAILED

    since = (now or datetime.now(UTC)) - timedelta(days=FAILURE_WINDOW_DAYS)
    started = sa.func.coalesce(Run.started_at, Run.created_at)
    failed = sa.case((sa.and_(Run.status.in_(RUN_FAILED), Run.started_at >= since), 1), else_=0)
    newest = (
        sa.select(
            Run.automation_id,
            Run.status,
            Run.handled,
            started.label("at"),
            sa.func.row_number().over(partition_by=Run.automation_id, order_by=(started.desc(), Run.created_at.desc())).label("rank"),
            sa.func.sum(failed).over(partition_by=Run.automation_id).label("failed"),
        )
        .where(Run.group_id == group_id, Run.automation_id.is_not(None))
        .subquery()
    )
    rows = (
        session.query(WorkspaceAutomationModel, newest.c.at, newest.c.status, newest.c.handled, IntegrationModel.enabled, newest.c.failed)
        .outerjoin(newest, sa.and_(newest.c.automation_id == WorkspaceAutomationModel.id, newest.c.rank == 1))
        .outerjoin(
            IntegrationModel,
            sa.and_(IntegrationModel.id == WorkspaceAutomationModel.source_integration_id, IntegrationModel.group_id == group_id),
        )
        .filter(WorkspaceAutomationModel.group_id == group_id)
        .order_by(WorkspaceAutomationModel.name)
        .all()
    )
    return [
        (
            wf,
            at,
            status,
            workflow_reason(
                enabled=wf.enabled,
                last_status=status,
                handled=bool(handled),
                integration_id=wf.source_integration_id,
                integration_enabled=integration_enabled,
            ),
            int(failed or 0),
        )
        for wf, at, status, handled, integration_enabled, failed in rows
    ]


def workflows_needing_a_look(session, group_id) -> int:
    return sum(1 for _, _, _, reason, _ in workflow_rows(session, group_id) if reason)


def incoming_webhooks_needing_a_look(session, group_id) -> int:
    """Enabled incoming webhooks that have never received a call. (Marvin does not record rejected deliveries — a bad token or signature
    only reaches the log — so "recent deliveries all rejected" cannot be told apart here; the page's filter uses the same single rule.)"""
    hook = WorkspaceIncomingWebhookModel
    return session.query(sa.func.count(hook.id)).filter(hook.group_id == group_id, hook.enabled.is_(True), hook.received_count == 0).scalar() or 0


def outgoing_webhooks_needing_a_look(session, group_id) -> int:
    """Enabled outgoing webhooks whose URL is an address the server won't post to (the rule WebhookCreate enforces in production; see
    ``webhook_attention``). Only enabled rows are read, and only their URLs."""
    from marvin.db.models.groups.webhooks import GroupWebhooksModel
    from marvin.schemas.group.webhook import webhook_attention

    urls = session.query(GroupWebhooksModel.url).filter(GroupWebhooksModel.group_id == group_id, GroupWebhooksModel.enabled.is_(True)).all()
    return sum(1 for (url,) in urls if webhook_attention(True, url))


def scheduled_task_reason(*, enabled: bool, last_status: str | None, system: bool, integration_id: Any, blueprint: str | None) -> str | None:
    """Why a scheduled task needs a look, or None: it is on and its last run failed or timed out.

    Marvin's own tasks are the platform's to watch, not the workspace's; a task a removed integration left behind (a blueprint, no
    integration) is for "Delete all of these"; a task that is switched off was dealt with.
    """
    if system or not enabled or last_status not in ("failed", "timeout"):
        return None
    if blueprint and integration_id is None:
        return None
    return LAST_RUN_FAILED


def scheduled_task_reason_of(task: ScheduledTaskModel) -> str | None:
    return scheduled_task_reason(
        enabled=task.enabled,
        last_status=task.last_status,
        system=task.group_id is None,
        integration_id=task.source_integration_id,
        blueprint=task.source_blueprint,
    )


def scheduled_tasks_needing_a_look(session, group_id) -> int:
    tasks = session.query(ScheduledTaskModel).filter(ScheduledTaskModel.group_id == group_id).all()
    return sum(1 for task in tasks if scheduled_task_reason_of(task))


@dataclass(frozen=True)
class Kind:
    key: str  # "workflows" …
    page: str  # where its items are listed, filtered to the flagged ones
    count: Callable[[Any, Any], int]  # (session, group_id) -> how many need a look


_KINDS: list[Kind] = []


def register(key: str, page: str, count: Callable[[Any, Any], int]) -> None:
    """Add a kind to the summary. ``page`` is the list page's URL with its Needs-attention filter on (``?status=attention``)."""
    _KINDS[:] = [k for k in _KINDS if k.key != key] + [Kind(key, page, count)]


def summary(session, group_id) -> dict:
    """``{"total": N, "kinds": {key: count}, "first_page": url | None}`` — kinds in registration order; the first page is that of the first kind
    with something flagged. A kind whose count fails counts as 0: one broken check never sinks the others."""
    kinds: dict[str, int] = {}
    first_page: str | None = None
    for kind in _KINDS:
        try:
            n = int(kind.count(session, group_id) or 0)
        except Exception:
            session.rollback()
            logger.warning("attention: the %s count failed", kind.key, exc_info=True)
            n = 0
        kinds[kind.key] = n
        if n and first_page is None:
            first_page = kind.page
    return {"total": sum(kinds.values()), "kinds": kinds, "first_page": first_page}


# ── the kinds ───────────────────────────────────────────────────────────────────────────────────────────────────
register("workflows", "/automation/workflows?status=attention", workflows_needing_a_look)
register("incoming_webhooks", "/automation/incoming-webhooks?status=attention", incoming_webhooks_needing_a_look)
register("outgoing_webhooks", "/automation/webhooks?status=attention", outgoing_webhooks_needing_a_look)
register("scheduled_tasks", "/workspace/scheduled-tasks?status=attention", scheduled_tasks_needing_a_look)
