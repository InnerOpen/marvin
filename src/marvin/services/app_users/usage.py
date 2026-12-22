"""What each site person has cost: AI and integration runs attributed to them (core/acting.py), by calendar month, and the cap on it.

No ledger table: every run already records its estimated cost, and ``ai_executions.app_account_id`` says whose it was. Unlike the workspace's
own AI total, an integration's calls (an image or speech service) count here: that is usually what a person's request costs.
Deleting an account clears the attribution on its runs (privacy over billing), so a deleted person's past spend drops out of these numbers.
"""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime

from sqlalchemy import func
from sqlalchemy.orm import Session

from marvin.db.models.app_users import AppAccounts, AppWorkspaceSettings
from marvin.db.models.groups.ai_executions import AIExecutionModel as Run

COMPLETED = "completed"


def month_start(now: datetime | None = None) -> datetime:
    now = now or datetime.now(UTC)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def month_end(start: datetime) -> datetime:
    return start.replace(year=start.year + start.month // 12, month=start.month % 12 + 1)


def parse_month(label: str | None, now: datetime | None = None) -> datetime:
    """`2026-12` as the month's first instant; the current month when none is given."""
    if not label:
        return month_start(now)
    try:
        year, month = label.split("-")
        return datetime(int(year), int(month), 1, tzinfo=UTC)
    except (ValueError, TypeError):
        raise ValueError("The month looks like 2026-12.") from None


def cap(session: Session, workspace_id) -> float | None:
    row = session.query(AppWorkspaceSettings.person_month_usd).filter_by(workspace_id=workspace_id).scalar()
    return float(row) if row else None


def _window(query, workspace_id, start: datetime):
    return query.filter(Run.group_id == workspace_id, Run.created_at >= start, Run.created_at < month_end(start), Run.status == COMPLETED)


def month_total(session: Session, workspace_id, now: datetime | None = None) -> tuple[int, float]:
    """(runs, estimated cost) of everything done for site people this month, as one query (the overview's per-person table is the dear one)."""
    runs, cost = _window(
        session.query(func.count(Run.id), func.coalesce(func.sum(Run.estimated_cost_usd), 0.0)).filter(Run.app_account_id.isnot(None)),
        workspace_id,
        month_start(now),
    ).one()
    return int(runs or 0), float(cost or 0.0)


def spent(session: Session, workspace_id, account_id, now: datetime | None = None) -> float:
    q = _window(
        session.query(func.coalesce(func.sum(Run.estimated_cost_usd), 0.0)).filter(Run.app_account_id == account_id), workspace_id, month_start(now)
    )
    return float(q.scalar() or 0.0)


def by_person(session: Session, workspace_id, start: datetime | None = None) -> list[dict]:
    """Every site person with runs in the month: runs, tokens, estimated cost, and runs not yet priced (cost unknown)."""
    start = start or month_start()
    rows = (
        _window(
            session.query(
                Run.app_account_id,
                func.count(Run.id),
                func.coalesce(func.sum(Run.total_tokens), 0),
                func.coalesce(func.sum(Run.estimated_cost_usd), 0.0),
            ).filter(Run.app_account_id.isnot(None)),
            workspace_id,
            start,
        )
        .group_by(Run.app_account_id)
        .all()
    )
    emails = {a.id: a.email for a in session.query(AppAccounts).filter_by(workspace_id=workspace_id)}
    limit = cap(session, workspace_id)
    out = []
    for account_id, runs, tokens, cost in rows:
        unpriced = (
            _window(
                session.query(func.count(Run.id)).filter(Run.app_account_id == account_id, Run.estimated_cost_usd.is_(None), Run.total_tokens > 0),
                workspace_id,
                start,
            ).scalar()
            or 0
        )
        out.append(
            {
                "account_id": account_id,
                "email": emails.get(account_id),
                "runs": int(runs),
                "tokens": int(tokens),
                "cost_usd": round(float(cost), 6),
                "unpriced_runs": int(unpriced),
                "cap_usd": limit,
                "over_cap": bool(limit and float(cost) >= limit),
            }
        )
    return sorted(out, key=lambda r: r["cost_usd"], reverse=True)


def as_csv(month_label: str, rows: list[dict]) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["month", "email", "runs", "tokens", "estimated_cost_usd", "unpriced_runs", "cap_usd"])
    for r in rows:
        writer.writerow(
            [month_label, r["email"] or "(deleted account)", r["runs"], r["tokens"], f"{r['cost_usd']:.6f}", r["unpriced_runs"], r["cap_usd"] or ""]
        )
    return out.getvalue()


def blocked_reason(session: Session, workspace_id, account_id, now: datetime | None = None) -> str | None:
    """Why this person's next AI run must be refused: they have reached the month's cap. Says so with an event, once a month."""
    limit = cap(session, workspace_id)
    if not limit:
        return None
    used = spent(session, workspace_id, account_id, now)
    if used < limit:
        return None
    _announce_once(session, workspace_id, account_id, limit, used, now)
    return f"You have reached your monthly limit (${limit:.2f}). It starts again next month."


def _announce_once(session: Session, workspace_id, account_id, limit: float, used: float, now: datetime | None) -> None:
    from marvin.db.models.groups import Groups
    from marvin.db.models.platform.event_log import EventLogModel
    from marvin.services.app_users import events as site_events
    from marvin.services.event_bus_service.event_bus_service import EventBusService

    already = (
        session.query(EventLogModel.id)
        .filter(
            EventLogModel.workspace_id == workspace_id,
            EventLogModel.event_type == "app_usage_cap_reached",
            EventLogModel.entity_id == account_id,
            EventLogModel.occurred_at >= month_start(now),
        )
        .first()
    )
    if already is None:
        site_events.cap_reached(EventBusService(bg_tasks=None, session=session), session.get(Groups, workspace_id), account_id, limit, used)
