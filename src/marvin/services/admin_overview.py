"""Admin → Overview, the platform's own dashboard: a health strip (one dot per thing that can be wrong, each with the
page that explains it), every workspace at a glance, and AI spend by day across the platform with the share the
providers' prompt caches served. Each part is best-effort: one failing never blanks the others.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

import sqlalchemy as sa

from marvin.core.coerce import naive_utc

logger = logging.getLogger(__name__)

SPEND_DAYS = 30
PRICE_FEED_STALE_HOURS = 48
OK, WARN, BAD, OFF = "ok", "warn", "bad", "off"


@dataclass
class HealthDot:
    key: str
    label: str
    tone: str  # ok | warn | bad | off
    href: str


@dataclass
class WorkspaceRow:
    id: str
    name: str
    slug: str
    entries: int = 0
    members: int = 0
    ai_spend_month: float = 0.0
    ai_limit_month: float | None = None
    open_alerts: int = 0
    last_activity: datetime | None = None


@dataclass
class SpendDay:
    day: date
    cost: float = 0.0
    runs: int = 0
    prompt_tokens: int = 0
    cached_tokens: int = 0


@dataclass
class SignIn:
    user_id: str
    name: str
    username: str
    at: datetime


@dataclass
class Overview:
    health: list[HealthDot] = field(default_factory=list)
    workspaces: list[WorkspaceRow] = field(default_factory=list)
    spend: list[SpendDay] = field(default_factory=list)
    sign_ins: list[SignIn] = field(default_factory=list)
    plugin_updates: list = field(default_factory=list)  # services/plugin_updates.PluginUpdate


def _month_start(now: datetime) -> datetime:
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


# ── health ───────────────────────────────────────────────────────────────────

_CHECK_FAILED = {
    "backups": ("Backups", "/admin/backup-health"),
    "tasks": ("Tasks", "/admin/scheduled-tasks"),
    "alerts": ("Integration alerts", "/admin/alerts"),
    "unpriced": ("AI pricing", "/admin/ai-pricing"),
    "price_feed": ("Price feed", "/admin/ai-pricing"),
    "push": ("Push", "/admin/site-settings"),
    "ui_address": ("Email links", "/admin/site-settings"),
    "plugins": ("Plugin updates", "/admin/plugins"),
}
"""A health check's name and the page that explains it, for the dot shown when the check itself crashed."""


def _health(session, now: datetime) -> list[HealthDot]:
    from marvin.core.config import get_app_settings

    dots: list[HealthDot] = []
    settings = get_app_settings()

    def safely(fn):
        try:
            dot = fn()
            if dot:
                dots.append(dot)
        except Exception:  # noqa: BLE001 — a check that crashes shows as "check failed", never the page and never as healthy
            session.rollback()
            logger.warning("overview health dot %s failed", fn.__name__, exc_info=True)
            label, href = _CHECK_FAILED.get(fn.__name__, (fn.__name__.replace("_", " ").capitalize(), "/admin"))
            dots.append(HealthDot(fn.__name__, f"{label} (check failed)", WARN, href))

    def backups():
        from marvin.services.backup_health import all_targets

        targets = all_targets(session, now)
        bad = [t for t in targets if t.state not in ("ok", "unknown")]
        if not targets:
            return HealthDot("backups", "No backup targets", OFF, "/admin/backup-health")
        return HealthDot(
            "backups", f"{len(bad)} backup problem{'s' if len(bad) != 1 else ''}" if bad else "Backups ok", BAD if bad else OK, "/admin/backup-health"
        )

    def tasks():
        from marvin.db.models.platform.scheduled_tasks import ScheduledTaskModel

        failing = (
            session.query(sa.func.count(ScheduledTaskModel.id))
            .filter(ScheduledTaskModel.enabled.is_(True), ScheduledTaskModel.last_status.in_(("failed", "error")))
            .scalar()
            or 0
        )
        return HealthDot(
            "tasks",
            f"{failing} failing task{'s' if failing != 1 else ''}" if failing else "Tasks ok",
            BAD if failing else OK,
            "/admin/scheduled-tasks",
        )

    def alerts():
        from marvin.db.models.groups.integration_errors import IntegrationAlertModel

        open_ = session.query(sa.func.count(IntegrationAlertModel.id)).filter(IntegrationAlertModel.resolved_at.is_(None)).scalar() or 0
        return HealthDot(
            "alerts",
            f"{open_} open integration alert{'s' if open_ != 1 else ''}" if open_ else "No open alerts",
            WARN if open_ else OK,
            "/admin/alerts",
        )

    def unpriced():
        from marvin.db.models.groups.ai_executions import AIExecutionModel as Run

        n = (
            session.query(sa.func.count(Run.id))
            .filter(Run.status == "completed", Run.estimated_cost_usd.is_(None), Run.total_tokens > 0, Run.started_at >= naive_utc(_month_start(now)))
            .scalar()
            or 0
        )
        return HealthDot("unpriced", f"{n} unpriced AI run{'s' if n != 1 else ''}" if n else "AI runs priced", WARN if n else OK, "/admin/ai-pricing")

    def price_feed():
        from marvin.services.ai.price_feed import status

        st = status(session)
        if not st.get("url"):
            return HealthDot("price_feed", "Price feed off", OFF, "/admin/ai-pricing")
        fetched = st.get("fetched_at")
        when = datetime.fromisoformat(fetched) if isinstance(fetched, str) else fetched
        if when is not None and when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
        stale = st.get("error") or when is None or now - when > timedelta(hours=PRICE_FEED_STALE_HOURS)
        return HealthDot("price_feed", "Price feed stale" if stale else "Price feed fresh", WARN if stale else OK, "/admin/ai-pricing")

    def push():
        ready = bool(settings.WEB_PUSH_ENABLED)  # the rule sending uses: both keys and a usable subject
        return HealthDot("push", "Push ready" if ready else "Push off", OK if ready else OFF, "/admin/site-settings")

    def ui_address():
        local = any(h in (settings.BASE_URL or "") for h in ("localhost", "127.0.0.1"))
        return HealthDot("ui_address", "Email links point at localhost" if local else "Email links ok", BAD if local else OK, "/admin/site-settings")

    def plugins():
        from marvin.services.plugin_updates import available_updates

        n = len(available_updates(session))
        return HealthDot("plugins", f"{n} plugin update{'s' if n != 1 else ''}" if n else "Plugins current", WARN if n else OK, "/admin/plugins")

    for check in (backups, tasks, alerts, unpriced, price_feed, push, ui_address, plugins):
        safely(check)
    return dots


# ── workspaces ───────────────────────────────────────────────────────────────


def _workspaces(session, now: datetime, failed: list[str] | None = None) -> list[WorkspaceRow]:
    """Every workspace with its numbers. A number that can't be read stays 0; its name is added to ``failed``, so the
    overview can say so instead of showing a zero."""
    failed = failed if failed is not None else []
    from marvin.db.models.groups import Groups
    from marvin.db.models.groups.ai_executions import AIExecutionModel as Run
    from marvin.db.models.groups.ai_settings import WorkspaceAISettingsModel
    from marvin.db.models.groups.integration_errors import IntegrationAlertModel
    from marvin.db.models.platform import Entries
    from marvin.db.models.platform.event_log import EventLogModel

    rows = {str(g.id): WorkspaceRow(id=str(g.id), name=g.name, slug=g.slug) for g in session.query(Groups).all()}

    def per_group(query):
        return {str(gid): value for gid, value in query.all() if str(gid) in rows}

    counts = [
        ("entries", session.query(Entries.group_id, sa.func.count(Entries.id)).group_by(Entries.group_id)),
        (
            "ai_spend_month",
            session.query(Run.group_id, sa.func.coalesce(sa.func.sum(Run.estimated_cost_usd), 0.0))
            .filter(Run.started_at >= naive_utc(_month_start(now)))
            .group_by(Run.group_id),
        ),
        (
            "open_alerts",
            session.query(IntegrationAlertModel.group_id, sa.func.count(IntegrationAlertModel.id))
            .filter(IntegrationAlertModel.resolved_at.is_(None))
            .group_by(IntegrationAlertModel.group_id),
        ),
        ("last_activity", session.query(EventLogModel.workspace_id, sa.func.max(EventLogModel.occurred_at)).group_by(EventLogModel.workspace_id)),
    ]
    for attr, query in counts:
        try:
            for gid, value in per_group(query).items():
                setattr(rows[gid], attr, round(float(value), 4) if attr == "ai_spend_month" else value)
        except Exception:  # noqa: BLE001 — a column that can't be read stays empty
            session.rollback()
            logger.warning("overview workspace column %s failed", attr, exc_info=True)
            failed.append(attr)
    try:
        from marvin.db.models.users.workspace_members import WorkspaceMembers

        members = session.query(WorkspaceMembers.group_id, sa.func.count(WorkspaceMembers.user_id)).group_by(WorkspaceMembers.group_id)
        for gid, n in per_group(members).items():
            rows[gid].members = n
    except Exception:  # noqa: BLE001
        session.rollback()
        logger.warning("overview workspace members failed", exc_info=True)
        failed.append("members")
    try:
        from marvin.services.ai.budget import limits_for

        for gid, cfg in per_group(session.query(WorkspaceAISettingsModel.group_id, WorkspaceAISettingsModel.budget_config)).items():
            rows[gid].ai_limit_month = limits_for(cfg).month_usd
    except Exception:  # noqa: BLE001
        session.rollback()
        logger.warning("overview AI limits failed", exc_info=True)
        failed.append("ai_limit_month")
    return sorted(rows.values(), key=lambda r: r.last_activity or datetime.min.replace(tzinfo=UTC), reverse=True)


# ── AI spend by day ──────────────────────────────────────────────────────────


def _spend(session, now: datetime, days: int = SPEND_DAYS) -> list[SpendDay]:
    from marvin.db.models.groups.ai_executions import AIExecutionModel as Run

    start = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    by_day = {(start + timedelta(days=i)).date(): SpendDay(day=(start + timedelta(days=i)).date()) for i in range(days)}
    day = sa.func.date(Run.started_at, type_=sa.Date)  # typed: SQLite returns the text, and `d in by_day` keys on dates
    q = (
        session.query(
            day,
            sa.func.coalesce(sa.func.sum(Run.estimated_cost_usd), 0.0),
            sa.func.count(Run.id),
            sa.func.coalesce(sa.func.sum(Run.prompt_tokens), 0),
            sa.func.coalesce(sa.func.sum(Run.cached_prompt_tokens), 0),
        )
        .filter(Run.started_at >= naive_utc(start))
        .group_by(day)
    )
    for d, cost, runs, prompt, cached in q.all():
        if d in by_day:
            by_day[d] = SpendDay(day=d, cost=round(float(cost), 4), runs=int(runs), prompt_tokens=int(prompt), cached_tokens=int(cached))
    return list(by_day.values())


SIGN_INS_SHOWN = 8


def _sign_ins(session, now: datetime) -> list[SignIn]:
    from marvin.db.models.users.users import Users

    rows = (
        session.query(Users.id, Users.full_name, Users.username, Users.last_login_at)
        .filter(Users.last_login_at.isnot(None))
        .order_by(Users.last_login_at.desc())
        .limit(SIGN_INS_SHOWN)
        .all()
    )
    return [SignIn(user_id=str(i), name=n or u or "", username=u or "", at=at) for i, n, u, at in rows]


def _plugin_updates(session, now: datetime) -> list:
    from marvin.services.plugin_updates import available_updates

    return available_updates(session, refresh_if_stale=False)  # the health dot already triggered any refresh


_SECTIONS = {
    "health": ("Health checks", "/admin"),
    "workspaces": ("Workspace figures", "/admin"),
    "spend": ("AI spend", "/admin/ai-pricing"),
    "sign_ins": ("Recent sign-ins", "/admin"),
    "plugin_updates": ("Plugin updates", "/admin/plugins"),
}
"""What each part of the overview is called when it could not be loaded, and the page to look at."""


def overview(session, now: datetime | None = None) -> Overview:
    """Every part of the overview. A part that fails is left empty and named in the health strip ("could not load"), so an
    empty list is never mistaken for a quiet platform; the rest still shows."""
    now = now or datetime.now(UTC)
    out = Overview()
    broken: list[HealthDot] = []
    parts = (("health", _health), ("workspaces", _workspaces), ("spend", _spend), ("sign_ins", _sign_ins), ("plugin_updates", _plugin_updates))
    for attr, fn in parts:
        label, href = _SECTIONS[attr]
        failed: list[str] = []
        try:
            setattr(out, attr, fn(session, now, failed) if attr == "workspaces" else fn(session, now))
        except Exception:  # noqa: BLE001 — a part that fails is empty and reported, the rest still shows
            session.rollback()
            logger.warning("admin overview: %s failed", attr, exc_info=True)
            failed = [attr]
        if failed:
            what = label if failed == [attr] else f"{label} ({', '.join(failed)})"
            broken.append(HealthDot(attr, f"{what} could not load", BAD, href))
    out.health.extend(broken)
    return out
