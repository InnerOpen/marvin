"""Deleting a workspace safely: what is at stake (the preview), the backup rule, and the `workspace_deleted` event.

Decisions 2026-10-18 (tasks/retire-platform-workspace-plan.md): an admin deletes a workspace by typing its name,
and only with a backup bundle of it from the last 24 hours — or with an explicit "delete without a backup".
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

BACKUP_MAX_AGE = timedelta(hours=24)
"""The newest bundle must be at most this old for a delete without an explicit skip."""


def _bundles(session: Session, group: Any, backup_dir: Path) -> list[tuple[Path, float]]:
    """The (path, mtime) of every backup bundle of ``group`` in ``backup_dir``. Bundles are
    ``<slug>-backup-<date>-<token>.zip``; a renamed workspace's earlier bundles carry its former slugs."""
    from marvin.services.backup_engine.layout import bundle_slug
    from marvin.services.group import backup_encryption
    from marvin.services.group.workspace_rename import former_slugs

    if not backup_dir.exists():
        return []
    slugs = list(dict.fromkeys([s for s in (group.slug, *former_slugs(session, group.id)) if s]))
    found = []
    for slug in slugs:
        for path in backup_encryption.bundle_files(backup_dir, f"{slug}-backup-*"):
            if bundle_slug(path.name) != slug:  # `a-backup-` must not match `a-backup-x-backup-...`'s owner
                continue
            found.append((path, path.stat().st_mtime))
    return found


def latest_bundle_at(session: Session, group: Any, backup_dir: Path) -> datetime | None:
    """When the newest backup bundle of ``group`` in ``backup_dir`` was written (UTC), or None."""
    times = [mtime for _, mtime in _bundles(session, group, backup_dir)]
    return datetime.fromtimestamp(max(times), UTC) if times else None


def latest_complete_bundle_at(session: Session, group: Any, backup_dir: Path) -> tuple[datetime | None, list[dict]]:
    """When the newest bundle of ``group`` that skipped nothing was written (UTC), or None; and, when the newest
    bundle overall skipped something, what it skipped (so the refusal can say). A bundle with no status record
    (made before one was kept, or by hand) counts as complete."""
    from marvin.repos.seed.bundle_status import incomplete_items

    newest_complete: float | None = None
    newest: tuple[float, list[dict]] | None = None
    for path, mtime in _bundles(session, group, backup_dir):
        gaps = incomplete_items(path)
        if newest is None or mtime > newest[0]:
            newest = (mtime, gaps)
        if not gaps and (newest_complete is None or mtime > newest_complete):
            newest_complete = mtime
    return (datetime.fromtimestamp(newest_complete, UTC) if newest_complete is not None else None), (newest[1] if newest else [])


def has_recent_bundle(last: datetime | None, now: datetime | None = None) -> bool:
    return last is not None and (now or datetime.now(UTC)) - last <= BACKUP_MAX_AGE


def preview(session: Session, group: Any, backup_dir: Path) -> dict:
    """The counts an admin should see before deleting ``group``."""
    from marvin.db.models.groups.integrations import IntegrationModel
    from marvin.db.models.groups.smtp_profiles import WorkspaceSMTPProfileModel
    from marvin.db.models.platform import Assets, Entries
    from marvin.db.models.platform.scheduled_tasks import ScheduledTaskModel
    from marvin.db.models.users.users import Users
    from marvin.db.models.users.workspace_members import WorkspaceMembers

    def count(model: Any, column: Any) -> int:
        return int(session.scalar(select(func.count()).select_from(model).where(column == group.id)) or 0)

    assets, asset_bytes = session.execute(
        select(func.count(Assets.id), func.coalesce(func.sum(Assets.file_size), 0)).where(Assets.group_id == group.id)
    ).one()
    last = latest_bundle_at(session, group, backup_dir)
    last_complete, _ = latest_complete_bundle_at(session, group, backup_dir)
    return {
        "workspace_id": group.id,
        "workspace_name": group.name,
        "members": count(WorkspaceMembers, WorkspaceMembers.group_id),
        "entries": count(Entries, Entries.group_id),
        "assets": int(assets or 0),
        "asset_bytes": int(asset_bytes or 0),
        "integrations": count(IntegrationModel, IntegrationModel.group_id),
        "scheduled_tasks": count(ScheduledTaskModel, ScheduledTaskModel.group_id),
        "smtp_profiles": count(WorkspaceSMTPProfileModel, WorkspaceSMTPProfileModel.group_id),
        "home_users": count(Users, Users.group_id),
        "last_backup_at": last,
        "backup_is_recent": has_recent_bundle(last_complete),  # a recent bundle that skipped something is not one to rely on
        "backup_max_age_hours": int(BACKUP_MAX_AGE.total_seconds() // 3600),
    }
