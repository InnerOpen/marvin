"""What a workspace Admin sees about its site's people: who signed up, who is locked, what is stored and where. Counts and dates, never contents."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from fastapi import HTTPException, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from marvin.db.models.app_users import AppAccounts, AppFiles, AppInvites, AppRecords, AppRecordTypes, AppSessions
from marvin.db.models.platform.api_clients import APIClients
from marvin.db.models.platform.auth_throttles import AuthThrottleModel
from marvin.db.models.users.users import Users
from marvin.db.models.users.workspace_members import WorkspaceMembers
from marvin.services.platform_policy import site_users

from . import private_files, usage
from .service import get_settings, hosted_url
from .throttle import ACCOUNT, _key


def _now() -> datetime:
    return datetime.now(UTC)


def locked_until(session: Session, workspace_id, emails: list[str] | None = None) -> dict[str, datetime]:
    """Emails refused right now on this site, with when it ends (only these `emails` when given). Includes emails nobody has an account for:
    someone guessing at them."""
    prefix = f"{workspace_id}:"
    rows = session.query(AuthThrottleModel).filter(AuthThrottleModel.scope == ACCOUNT, AuthThrottleModel.locked_until > _now())
    if emails is None:
        rows = rows.filter(AuthThrottleModel.key.like(f"{prefix}%"))
    else:
        rows = rows.filter(AuthThrottleModel.key.in_([f"{prefix}{e}" for e in emails]))
    return {r.key[len(prefix) :]: r.locked_until for r in rows}


def unlock(session: Session, workspace_id, email: str) -> None:
    """End a lockout on one email now (and forget its failures)."""
    session.query(AuthThrottleModel).filter_by(scope=ACCOUNT, key=_key(workspace_id, email)).delete(synchronize_session=False)
    session.commit()


PEOPLE_SORTS = ("newest", "oldest", "name", "signin")
PEOPLE_STATUSES = ("active", "disabled", "locked", "never")


def _like(text: str) -> str:
    """`text` as a contains-pattern, with LIKE's own wildcards taken literally (used with escape="\\")."""
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def accounts(
    session: Session,
    workspace_id,
    *,
    q: str | None = None,
    sort: str = "newest",
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict], int]:
    """One page of the site's accounts and how many match in all: status, when each signed up and last signed in, whether it is locked,
    how many sign-ins are open, and what it holds. `q` matches name or email; `status` is active, disabled, locked (right now) or
    never (has not signed in). What each holds is worked out for this page's accounts only, so a long list stays cheap."""
    now = _now()
    query = session.query(AppAccounts).filter(AppAccounts.workspace_id == workspace_id)
    # Locked right now: a row of the throttle table for this workspace and this account's email, asked of the database (the table also holds
    # emails nobody has an account for, which someone guessing can make many of).
    is_locked = (
        sa.exists()
        .where(
            AuthThrottleModel.scope == ACCOUNT,
            AuthThrottleModel.locked_until > now,
            AuthThrottleModel.key == sa.literal(f"{workspace_id}:") + AppAccounts.email,
        )
        .correlate(AppAccounts)
    )
    if q and q.strip():
        pattern = _like(q.strip())
        query = query.filter(or_(AppAccounts.email.ilike(pattern, escape="\\"), AppAccounts.full_name.ilike(pattern, escape="\\")))
    if status == "locked":
        query = query.filter(is_locked)
    elif status == "active":
        query = query.filter(AppAccounts.status == "active", ~is_locked)
    elif status == "disabled":
        query = query.filter(AppAccounts.status == "disabled")
    elif status == "never":
        query = query.filter(AppAccounts.last_sign_in_at.is_(None))
    total = query.count()
    if sort == "oldest":
        order = [AppAccounts.created_at.asc()]
    elif sort == "name":
        order = [func.lower(func.coalesce(AppAccounts.full_name, AppAccounts.email)).asc(), AppAccounts.email.asc()]
    elif sort == "signin":
        order = [AppAccounts.last_sign_in_at.is_(None), AppAccounts.last_sign_in_at.desc()]
    else:
        order = [AppAccounts.created_at.desc()]
    page = query.order_by(*order, AppAccounts.id).limit(max(1, min(limit, 200))).offset(max(0, offset)).all()
    ids = [a.id for a in page]
    if not ids:
        return [], total
    locks = locked_until(session, workspace_id, [a.email for a in page])
    open_by_account = dict(
        session.query(AppSessions.account_id, func.count(AppSessions.id))
        .filter(AppSessions.workspace_id == workspace_id, AppSessions.account_id.in_(ids), AppSessions.expires_at > now)
        .group_by(AppSessions.account_id)
        .all()
    )
    records = {
        owner: (count, int(size))
        for owner, count, size in session.query(
            AppRecords.owner_account_id, func.count(AppRecords.id), func.coalesce(func.sum(AppRecords.size_bytes), 0)
        )
        .filter(AppRecords.workspace_id == workspace_id, AppRecords.owner_account_id.in_(ids))
        .group_by(AppRecords.owner_account_id)
        .all()
    }
    files = {
        owner: (count, int(size))
        for owner, count, size in session.query(AppFiles.owner_account_id, func.count(AppFiles.id), func.coalesce(func.sum(AppFiles.size_bytes), 0))
        .filter(AppFiles.workspace_id == workspace_id, AppFiles.owner_account_id.in_(ids))
        .group_by(AppFiles.owner_account_id)
        .all()
    }
    ai = {row["account_id"]: row for row in usage.by_person(session, workspace_id)}
    out = []
    for a in page:
        r, f = records.get(a.id, (0, 0)), files.get(a.id, (0, 0))
        out.append(
            {
                "id": a.id,
                "email": a.email,
                "full_name": a.full_name,
                "status": a.status,
                "email_verified_at": a.email_verified_at,
                "created_at": a.created_at,
                "last_sign_in_at": a.last_sign_in_at,
                "locked_until": locks.get(a.email),
                "open_sign_ins": int(open_by_account.get(a.id, 0)),
                "records": r[0],
                "files": f[0],
                "bytes": r[1] + f[1],
                "ai_runs_this_month": ai.get(a.id, {}).get("runs", 0),
                "ai_cost_this_month_usd": ai.get(a.id, {}).get("cost_usd", 0.0),
            }
        )
    return out, total


def members_on_site(session: Session, workspace_id) -> list[dict]:
    """Workspace members who have used the site with their own login: their role, last use and open sign-ins."""
    now = _now()
    rows = (
        session.query(AppSessions.user_id, func.max(AppSessions.last_used_at), func.min(AppSessions.created_at), func.count(AppSessions.id))
        .filter(AppSessions.workspace_id == workspace_id, AppSessions.user_id.isnot(None))
        .group_by(AppSessions.user_id)
        .all()
    )
    out = []
    for user_id, last_used, first, _count in rows:
        user = session.get(Users, user_id)
        if user is None:
            continue
        role = user.get_workspace_role(workspace_id)
        open_now = (
            session.query(AppSessions)
            .filter(AppSessions.user_id == user_id, AppSessions.workspace_id == workspace_id, AppSessions.expires_at > now)
            .count()
        )
        out.append(
            {
                "user_id": user_id,
                "email": user.email,
                "role": getattr(role, "value", None),
                "last_used_at": last_used,
                "first_seen_at": first,
                "open_sign_ins": open_now,
            }
        )
    return sorted(out, key=lambda r: r["last_used_at"] or datetime.min.replace(tzinfo=UTC), reverse=True)


def pending_invites(session: Session, workspace_id) -> list[dict]:
    rows = (
        session.query(AppInvites)
        .filter(AppInvites.workspace_id == workspace_id, AppInvites.expires_at > _now())
        .order_by(AppInvites.created_at.desc())
    )
    by_id = {u.id: u.email for u in session.query(Users).filter(Users.id.in_([r.invited_by for r in rows if r.invited_by]))} if rows.count() else {}
    return [
        {"id": r.id, "email": r.email, "created_at": r.created_at, "expires_at": r.expires_at, "invited_by": by_id.get(r.invited_by)}
        for r in rows.all()
    ]


def revoke_invite(session: Session, workspace_id, invite_id) -> None:
    gone = session.query(AppInvites).filter_by(id=invite_id, workspace_id=workspace_id).delete(synchronize_session=False)
    if not gone:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invitation not found.")
    session.commit()


def sign_out_everywhere(session: Session, workspace_id, account_id) -> int:
    if session.query(AppAccounts.id).filter_by(id=account_id, workspace_id=workspace_id).one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found.")
    ended = session.query(AppSessions).filter_by(account_id=account_id, workspace_id=workspace_id).delete(synchronize_session=False)
    session.commit()
    return ended


def _admin_can_see(ownership: dict) -> list[str]:
    return ["display name"] if (ownership or {}).get("adminLabel") else []


def record_types_summary(session: Session, workspace_id) -> list[dict]:
    """Each kind of thing a package lets people own here: how many, how much space, how many people, and what admins may see of them."""
    record_stats = {
        type_id: (int(count), int(size), int(people))
        for type_id, count, size, people in session.query(
            AppRecords.record_type_id,
            func.count(AppRecords.id),
            func.coalesce(func.sum(AppRecords.size_bytes), 0),
            func.count(func.distinct(func.coalesce(AppRecords.owner_account_id, AppRecords.owner_user_id))),
        )
        .filter(AppRecords.workspace_id == workspace_id)
        .group_by(AppRecords.record_type_id)
        .all()
    }
    file_bytes = {
        type_id: (int(count), int(size))
        for type_id, count, size in session.query(AppRecords.record_type_id, func.count(AppFiles.id), func.coalesce(func.sum(AppFiles.size_bytes), 0))
        .join(AppFiles, AppFiles.record_id == AppRecords.id)
        .filter(AppRecords.workspace_id == workspace_id)
        .group_by(AppRecords.record_type_id)
        .all()
    }
    lines = []
    for t in session.query(AppRecordTypes).filter_by(group_id=workspace_id).order_by(AppRecordTypes.slug):
        count, size, people = record_stats.get(t.id, (0, 0, 0))
        files, fbytes = file_bytes.get(t.id, (0, 0))
        ownership = t.ownership_json or {}
        lines.append(
            {
                "slug": t.slug,
                "name": t.name,
                "route": t.route,
                "source_package": t.source_package,
                "records": count,
                "record_bytes": size,
                "files": files,
                "file_bytes": fbytes,
                "people": people,
                "admin_can_see": _admin_can_see(ownership),
                "accepts_files": bool(ownership.get("files")),
                "limits": ownership.get("limits") or {},
            }
        )
    return lines


def records_of(session: Session, workspace_id, *, account_id=None, user_id=None, limit: int = 50) -> list[dict]:
    """One person's records, by kind: counts, space and, where the package allows it, the display name of each. Never anything else inside."""
    owner = AppRecords.owner_account_id == account_id if account_id is not None else AppRecords.owner_user_id == user_id
    out = []
    file_totals = {
        rid: (int(count), int(size))
        for rid, count, size in session.query(AppFiles.record_id, func.count(AppFiles.id), func.coalesce(func.sum(AppFiles.size_bytes), 0))
        .filter(AppFiles.workspace_id == workspace_id, AppFiles.record_id.isnot(None))
        .group_by(AppFiles.record_id)
        .all()
    }
    for t in session.query(AppRecordTypes).filter_by(group_id=workspace_id).order_by(AppRecordTypes.slug):
        query = session.query(AppRecords).filter(AppRecords.workspace_id == workspace_id, AppRecords.record_type_id == t.id, owner)
        total = query.count()
        if total == 0:
            continue
        label_key = (t.ownership_json or {}).get("adminLabel")
        rows = query.order_by(AppRecords.update_at.desc(), AppRecords.id).limit(max(1, min(limit, 200))).all()
        items = []
        for r in rows:
            files_n, files_b = file_totals.get(r.id, (0, 0))
            label = (r.data_json or {}).get(label_key) if label_key else None
            items.append(
                {
                    "id": r.id,
                    "label": str(label)[:120] if isinstance(label, str) else None,
                    "created_at": r.created_at,
                    "updated_at": r.update_at,
                    "bytes": r.size_bytes,
                    "files": files_n,
                    "file_bytes": files_b,
                }
            )
        out.append(
            {
                "slug": t.slug,
                "name": t.name,
                "count": total,
                "bytes": int(query.with_entities(func.coalesce(func.sum(AppRecords.size_bytes), 0)).scalar()),
                "admin_can_see": _admin_can_see(t.ownership_json),
                "items": items,
            }
        )
    return out


def summary(session: Session, group) -> dict:
    """The few numbers the workspace Dashboard shows, cheaply (the overview's per-person AI table and storage are for its own page)."""
    workspace_id = group.id
    settings = get_settings(session, workspace_id)
    now = _now()
    base = session.query(AppAccounts).filter_by(workspace_id=workspace_id)
    runs, cost = usage.month_total(session, workspace_id)
    last_sign_in = session.query(func.max(AppAccounts.last_sign_in_at)).filter(AppAccounts.workspace_id == workspace_id).scalar()
    return {
        "platform_enabled": site_users().enabled,
        "signin_enabled": bool(settings and settings.signin_enabled),
        "accounts": base.count(),
        "active": base.filter_by(status="active").count(),
        "signed_up_last_7_days": base.filter(AppAccounts.created_at > now - timedelta(days=7)).count(),
        "last_sign_in_at": last_sign_in,
        "pending_invites": session.query(AppInvites).filter(AppInvites.workspace_id == workspace_id, AppInvites.expires_at > now).count(),
        "locked": len(locked_until(session, workspace_id)),
        "ai_runs_this_month": runs,
        "ai_cost_this_month_usd": round(cost, 6),
    }


def overview(session: Session, group) -> dict:
    """The page's headline: the switch, whether a site can actually reach it, the people in numbers, and the storage with its backup limit."""
    workspace_id = group.id
    settings = get_settings(session, workspace_id)
    now = _now()
    week = now - timedelta(days=7)
    base = session.query(AppAccounts).filter_by(workspace_id=workspace_id)
    locks = locked_until(session, workspace_id)
    last_sign_up = base.order_by(AppAccounts.created_at.desc()).first()
    last_sign_in = base.filter(AppAccounts.last_sign_in_at.isnot(None)).order_by(AppAccounts.last_sign_in_at.desc()).first()
    last_member = (
        session.query(func.max(AppSessions.last_used_at)).filter(AppSessions.workspace_id == workspace_id, AppSessions.user_id.isnot(None)).scalar()
    )
    clients = [
        c.name
        for c in session.query(APIClients).filter(APIClients.group_id == workspace_id, APIClients.enabled.is_(True), APIClients.revoked_at.is_(None))
        if (c.permissions or {}).get("app:signin") is True
    ]
    file_count, file_bytes = (
        session.query(func.count(AppFiles.id), func.coalesce(func.sum(AppFiles.size_bytes), 0)).filter(AppFiles.workspace_id == workspace_id).one()
    )
    record_count, record_bytes = (
        session.query(func.count(AppRecords.id), func.coalesce(func.sum(AppRecords.size_bytes), 0))
        .filter(AppRecords.workspace_id == workspace_id)
        .one()
    )
    ai_rows = usage.by_person(session, workspace_id)
    from marvin.core.config import get_app_settings
    from marvin.services import backup_runner

    backed_up = bool(backup_runner.parse_targets(get_app_settings().BACKUP_TARGETS))  # a backup target exists: the job mirrors app_private to it

    return {
        "signin_enabled": bool(settings and settings.signin_enabled),
        "platform_enabled": site_users().enabled,
        "registration_mode": settings.registration_mode if settings else "invite",
        "site_url": settings.site_url if settings else None,
        "hosted_sign_in_url": hosted_url(group, "sign-in"),
        "person_month_usd": settings.person_month_usd if settings else None,
        "ai_this_month": {
            "runs": sum(r["runs"] for r in ai_rows),
            "cost_usd": round(sum(r["cost_usd"] for r in ai_rows), 6),
            "cap_usd": settings.person_month_usd if settings else None,
            "people_over_cap": sum(1 for r in ai_rows if r["over_cap"]),
        },
        "clients_with_signin": clients,
        "people": {
            "accounts": base.count(),
            "active": base.filter_by(status="active").count(),
            "disabled": base.filter_by(status="disabled").count(),
            "locked": len(locks),
            "signed_up_last_7_days": base.filter(AppAccounts.created_at > week).count(),
            "last_sign_up_at": last_sign_up.created_at if last_sign_up else None,
            "last_sign_in_at": last_sign_in.last_sign_in_at if last_sign_in else None,
            "last_member_sign_in_at": last_member,
            "open_sign_ins": session.query(AppSessions).filter(AppSessions.workspace_id == workspace_id, AppSessions.expires_at > now).count(),
            "pending_invites": session.query(AppInvites).filter(AppInvites.workspace_id == workspace_id, AppInvites.expires_at > now).count(),
            "members_using_site": session.query(AppSessions.user_id)
            .filter(AppSessions.workspace_id == workspace_id, AppSessions.user_id.isnot(None))
            .distinct()
            .count(),
        },
        "storage": {
            "records": int(record_count),
            "record_bytes": int(record_bytes),
            "files": int(file_count),
            "file_bytes": int(file_bytes),
            "files_location": str(private_files._base() / str(workspace_id)),
            "in_marvin_backups": {"accountsAndRecords": True, "privateFiles": backed_up},
            "note": (
                "Accounts and records are in the database, so Marvin's database backups include them. Private files are on this server's disk "
                + (
                    "and are copied to the backup target with them (never to public storage), unless the backup job has BACKUP_PRIVATE_FILES off."
                    if backed_up
                    else "and are NOT in Marvin's backups, because no backup target is set up: back up that folder yourself."
                )
            ),
        },
        "record_types": record_types_summary(session, workspace_id),
        "members_with_role": session.query(WorkspaceMembers).filter_by(group_id=workspace_id).count(),
    }
