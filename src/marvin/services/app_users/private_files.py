"""The private store for what people keep on a site: bytes on disk, found only through an ``app_files`` row.

Never the public storage. Marvin serves everything under its asset root at ``/assets`` by key, so a person's file written there would be
reachable by anyone who has the address. This store lives in its own folder beside the data (``app_private``), is not mounted anywhere,
and is only read by the signed-in owner's download route. Names on disk are random ids; nothing about a person or a file name is in a path.

On the workspace's own cloud storage (S3 or R2) a private prefix would still be a public bucket, protected by nothing but a secret key.
Until a private-bucket mode exists, files stay on the server's own disk.

BACKUPS: the backup job (`marvin.scripts.backup`, `backup_engine.engine.backup_private_files`) mirrors this folder to each backup target under
``private/<workspace>/<file>``, never to the public asset bucket, and removes the copy of a file whose row is gone. Restore brings it back
(``restore --into DIR``). ``BACKUP_PRIVATE_FILES=false`` on the job turns it off.

KNOWN LIMITS:
- The folder must be on the persistent volume, and the backup job must mount it (it reads it like it reads the config and local assets).
- A private bucket mode (these files on a workspace's own cloud storage instead of the server's disk) does not exist: on S3 or R2 a private
  prefix would still be a public bucket protected by nothing but a secret key, so files stay on the server's own disk.
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import event
from sqlalchemy.orm import Session

from marvin.core.config import get_app_dirs
from marvin.db.models.app_users import AppFiles

CHUNK = 1024 * 1024
UNATTACHED_HOURS = 24
SWEEP_GRACE_SECONDS = 3600  # bytes younger than this are never swept: their row may not be committed yet, or the upload still arriving

logger = logging.getLogger(__name__)
_PENDING = "app_private_pending"
_WRITTEN = "app_private_written"  # bytes written in this transaction, removed if it rolls back


def _later(session: Session, action) -> None:
    """Run `action` once this session's transaction has committed. Files are removed only after the rows that justify it are really gone, so a
    rolled-back delete never leaves rows pointing at missing bytes."""
    session.info.setdefault(_PENDING, []).append(action)


def remove_on_rollback(session: Session, workspace_id, file_id) -> None:
    """Bytes just written for a row this session has not committed yet: if the transaction rolls back, they go too, so a failure after the
    write leaves no bytes without a row. Once it commits they are the row's."""
    session.info.setdefault(_WRITTEN, []).append((workspace_id, file_id))


@event.listens_for(Session, "after_commit")
def _run_after_commit(session: Session) -> None:
    if session.in_nested_transaction():
        return  # releasing a savepoint is not the outer commit
    session.info.pop(_WRITTEN, None)  # committed: the bytes now have their rows
    for action in session.info.pop(_PENDING, []):
        try:
            action()
        except OSError:
            logger.exception("could not remove a private file after commit")


@event.listens_for(Session, "after_rollback")
def _forget_on_rollback(session: Session) -> None:
    if session.in_nested_transaction():
        return  # a rolled-back savepoint says nothing about the outer transaction
    session.info.pop(_PENDING, None)
    for workspace_id, file_id in session.info.pop(_WRITTEN, []):
        try:
            remove_bytes(workspace_id, file_id)
        except OSError:
            logger.exception("could not remove a private file after a rollback")


class TooLarge(Exception):
    pass


class StoreUnsafe(Exception):
    """The private folder is inside the public asset root: nothing is written."""


def _base() -> Path:
    return get_app_dirs().DATA_DIR / "app_private"


def root() -> Path:
    """The private folder, once it is known not to sit under the public asset root (compared fully resolved, so a relative DATA_DIR, a
    symlink or a different spelling of the same place is caught). Reading and writing go through this."""
    from marvin.core.config import get_app_settings

    path = _base().resolve()
    configured = get_app_settings().STORAGE_LOCAL_ROOT
    exposed = {Path(get_app_dirs().ASSETS_DIR).resolve(), *([Path(configured).resolve()] if configured else [])}
    if any(path == place or path.is_relative_to(place) for place in exposed):
        raise StoreUnsafe("The private file folder is inside the public storage root; refusing to write there.")
    return path


def _path(workspace_id, file_id) -> Path:
    return root() / str(workspace_id) / str(file_id)


def _removal_path(workspace_id, file_id) -> Path:
    """Removing never refuses: a misconfigured root must not stop a person's data being deleted."""
    return _base() / str(workspace_id) / str(file_id)


def write(workspace_id, file_id, chunks, max_bytes: int) -> tuple[int, str]:
    """Write a stream to disk, refusing past ``max_bytes`` while it is still arriving. Returns (size, sha256)."""
    target = _path(workspace_id, file_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(".part")
    digest, size = hashlib.sha256(), 0
    try:
        with open(temp, "wb") as out:
            for chunk in chunks:
                size += len(chunk)
                if size > max_bytes:
                    raise TooLarge
                digest.update(chunk)
                out.write(chunk)
        os.replace(temp, target)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
    return size, digest.hexdigest()


def path_of(workspace_id, file_id) -> Path | None:
    path = _path(workspace_id, file_id)
    return path if path.is_file() else None


def remove_bytes(workspace_id, file_id) -> None:
    _removal_path(workspace_id, file_id).unlink(missing_ok=True)


def delete_files(session: Session, rows: list[AppFiles]) -> None:
    """Remove these files' rows now and their bytes once the transaction commits."""
    for row in rows:
        workspace_id, file_id = row.workspace_id, row.id
        _later(session, lambda w=workspace_id, f=file_id: _removal_path(w, f).unlink(missing_ok=True))
        session.delete(row)


def remove_workspace_files(session: Session, workspace_id) -> None:
    """Before a workspace is deleted: its rows cascade away with it, the bytes do not (they go when the delete commits)."""
    session.query(AppFiles).filter(AppFiles.workspace_id == workspace_id).delete(synchronize_session=False)
    folder = _base() / str(workspace_id)
    _later(session, lambda: shutil.rmtree(folder, ignore_errors=True))


def remove_user_files(session: Session, user_id) -> None:
    """Before a Marvin user is deleted: the files they kept on sites go with them (when the delete commits); the rows cascade."""
    for workspace_id, file_id in session.query(AppFiles.workspace_id, AppFiles.id).filter(AppFiles.owner_user_id == user_id).all():
        _later(session, lambda w=workspace_id, f=file_id: _removal_path(w, f).unlink(missing_ok=True))


def sweep(session: Session) -> int:
    """Remove unattached uploads older than a day, and bytes on disk with no row that are older than an hour. Returns how many went."""
    gone = 0
    cutoff = datetime.now(UTC) - timedelta(hours=UNATTACHED_HOURS)
    stale = session.query(AppFiles).filter(AppFiles.record_id.is_(None), AppFiles.created_at < cutoff).all()
    gone += len(stale)
    delete_files(session, stale)
    session.commit()
    base = _base()
    if base.is_dir():
        known = {str(i) for (i,) in session.query(AppFiles.id).all()}
        settled = time.time() - SWEEP_GRACE_SECONDS
        for folder in base.iterdir():
            if not folder.is_dir():
                continue
            for item in folder.iterdir():
                try:
                    if item.stat().st_mtime < settled and (item.name.endswith(".part") or item.name not in known):
                        item.unlink(missing_ok=True)
                        gone += 1
                except OSError:
                    continue
    return gone
