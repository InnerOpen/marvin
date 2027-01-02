"""A person's private files: upload, download, delete, and how a record takes hold of them.

A file is uploaded for a record type that accepts files (``ownership.files``: types and size), then named in a record's ``asset`` or
``asset-list`` field. Saving the record attaches it; a record can only name files of its own owner, and a file belongs to one record.
Downloads are attachments, never rendered by the browser, and carry no caching. Deleting a record, its owner or an account takes the
files with it, bytes included.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from marvin.db.models.app_users import AppFiles, AppRecords, AppRecordTypes
from marvin.services.platform_policy import site_users
from marvin.services.storage.keys import content_disposition

from . import private_files
from .record_types import DEFAULT_MAX_FILE_MB, DEFAULT_MAX_STORAGE_MB, FILE_FIELD_TYPES
from .service import Principal

MAX_FILES_PER_ACCOUNT = 500


def _owner_filter(principal: Principal):
    return AppFiles.owner_account_id == principal.id if principal.kind == "account" else AppFiles.owner_user_id == principal.id


def _owned(session: Session, principal: Principal):
    return session.query(AppFiles).filter(AppFiles.workspace_id == principal.workspace_id, _owner_filter(principal))


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found.")


def allowed(rtype: AppRecordTypes, content_type: str) -> bool:
    types = ((rtype.ownership_json or {}).get("files") or {}).get("types") or []
    return any(t == content_type or (t.endswith("/*") and content_type.startswith(t[:-1])) for t in types)


def max_bytes(rtype: AppRecordTypes) -> int:
    """The largest upload for this kind of record: what the package asks for, never more than Marvin allows (Admin > Site settings)."""
    asked = int(((rtype.ownership_json or {}).get("files") or {}).get("maxSizeMb", DEFAULT_MAX_FILE_MB))
    return min(asked, site_users().max_file_mb) * 1024 * 1024


def storage_cap(rtype: AppRecordTypes) -> int:
    asked = int((rtype.ownership_json or {}).get("limits", {}).get("maxStorageMbPerAccount", DEFAULT_MAX_STORAGE_MB))
    return min(asked, site_users().max_storage_mb) * 1024 * 1024


def clean_content_type(value: str | None) -> str:
    return (value or "application/octet-stream").split(";")[0].strip().lower()


def check_accepts(rtype: AppRecordTypes, content_type: str) -> None:
    """This kind of record takes files, and files of this type (already cleaned with ``clean_content_type``)."""
    if not (rtype.ownership_json or {}).get("files"):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This kind of record does not take files.")
    if len(content_type) > 127 or not allowed(rtype, content_type):
        raise HTTPException(status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail=f"Files of type {content_type} are not accepted here.")


def room_for(session: Session, principal: Principal, rtype: AppRecordTypes) -> int:
    """How many bytes this person may still store, once the file count and file space allow another file at all."""
    if _owned(session, principal).count() >= MAX_FILES_PER_ACCOUNT:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"You can keep at most {MAX_FILES_PER_ACCOUNT} files; delete some first.")
    used = int(
        session.query(func.coalesce(func.sum(AppFiles.size_bytes), 0))
        .filter(AppFiles.workspace_id == principal.workspace_id, _owner_filter(principal))
        .scalar()
    )
    room = storage_cap(rtype) - used
    if room <= 0:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="You have used all of your file space.")
    return room


def upload(session: Session, principal: Principal, rtype: AppRecordTypes, file: UploadFile, declared_length: int | None) -> AppFiles:
    content_type = clean_content_type(file.content_type)
    check_accepts(rtype, content_type)
    limit = max_bytes(rtype)
    if declared_length is not None and declared_length > limit + 64 * 1024:  # the multipart framing is a little over the file itself
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail=f"A file can be at most {limit // (1024 * 1024)} MB.")
    row = store(session, principal, rtype, iter(lambda: file.file.read(private_files.CHUNK), b""), name=file.filename, content_type=content_type)
    session.commit()
    return row


def store(session: Session, principal: Principal, rtype: AppRecordTypes, chunks, *, name: str | None, content_type: str | None) -> AppFiles:
    """Keep bytes as one of this person's private files, with every check an upload has (the type takes files of this kind, its size, the
    person's file count and file space). The row is added, not committed: it is the caller's transaction, and if that rolls back the bytes
    are removed with it. An upload and a workflow's record step both come through here."""
    content_type = clean_content_type(content_type)
    check_accepts(rtype, content_type)
    room = room_for(session, principal, rtype)
    file_id = uuid.uuid4()
    try:
        size, digest = private_files.write(principal.workspace_id, file_id, chunks, min(max_bytes(rtype), room))
    except private_files.TooLarge:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="That file is too large, or would use more than your file space."
        ) from None
    except private_files.StoreUnsafe:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Private file storage is not set up safely here.") from None
    if size == 0:
        private_files.remove_bytes(principal.workspace_id, file_id)
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="That file is empty.")
    private_files.remove_on_rollback(session, principal.workspace_id, file_id)
    owner = {"owner_account_id": principal.id} if principal.kind == "account" else {"owner_user_id": principal.id}
    name = (name or "file").replace("\\", "/").rsplit("/", 1)[-1][:255] or "file"
    row = AppFiles(
        session=session,
        workspace_id=principal.workspace_id,
        name=name,
        content_type=content_type,
        size_bytes=size,
        sha256=digest,
        **owner,
    )
    row.id = file_id  # the bytes are already on disk under this id (the model's own init does not take one)
    session.add(row)
    session.flush()
    return row


def get_file(session: Session, principal: Principal, file_id) -> AppFiles:
    row = _owned(session, principal).filter(AppFiles.id == file_id).one_or_none()
    if row is None:
        raise _not_found()
    return row


def download_headers(row: AppFiles) -> dict:
    return {
        "Content-Disposition": content_disposition(row.name, "attachment") or "attachment",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
        "Content-Security-Policy": "default-src 'none'; sandbox",
    }


def delete_file(session: Session, principal: Principal, file_id) -> None:
    row = get_file(session, principal, file_id)
    if row.record_id is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="That file is part of a record; change or delete the record.")
    private_files.delete_files(session, [row])
    session.commit()


# --- records taking hold of files ----------------------------------------------------------------------------------------


def file_ids(rtype: AppRecordTypes, data: dict[str, Any]) -> set[str]:
    ids: set[str] = set()
    for field in (rtype.schema_json or {}).get("fields", []):
        if field.get("type") not in FILE_FIELD_TYPES:
            continue
        value = data.get(field["key"])
        ids.update([value] if isinstance(value, str) else [v for v in (value or []) if isinstance(v, str)])
    return ids


def canonicalize(rtype: AppRecordTypes, data: dict[str, Any]) -> dict[str, Any]:
    """The record's data with every file id in its one canonical spelling (lower-case, hyphenated). Without this an upper-case id attaches a
    file but never matches when the record is next changed, and the change would delete it."""
    fixed = dict(data)
    for field in (rtype.schema_json or {}).get("fields", []):
        if field.get("type") not in FILE_FIELD_TYPES or field["key"] not in fixed:
            continue
        value = fixed[field["key"]]
        try:
            if isinstance(value, str):
                fixed[field["key"]] = str(uuid.UUID(value))
            elif isinstance(value, list):
                fixed[field["key"]] = [str(uuid.UUID(v)) for v in value]
        except (ValueError, TypeError, AttributeError):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="A file named in this record is not valid.") from None
    return fixed


def check_usable(session: Session, principal: Principal, ids: set[str], rtype: AppRecordTypes, record_id=None) -> list[AppFiles]:
    """The files a record names must be this person's own, free (or already this record's), and fit this record type's file rules (an upload
    made for one kind of record does not slip into another). Anything else reads as not found."""
    if not ids:
        return []
    try:
        wanted = {uuid.UUID(i) for i in ids}
    except ValueError:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="A file named in this record is not valid.") from None
    rows = _owned(session, principal).filter(AppFiles.id.in_(wanted)).all()
    if len(rows) != len(wanted) or any(r.record_id not in (None, record_id) for r in rows):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="A file named in this record is not yours or is already used.")
    # A file already on this record stays on it when Marvin's ceiling is lowered later: only a file being added has to fit the size now.
    if any(not allowed(rtype, r.content_type) or (r.size_bytes > max_bytes(rtype) and not (record_id and r.record_id == record_id)) for r in rows):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="A file named in this record is not a kind this record accepts.")
    return rows


def list_files(session: Session, principal: Principal, limit: int, offset: int) -> tuple[list[AppFiles], int]:
    query = _owned(session, principal)
    return query.order_by(AppFiles.created_at.desc(), AppFiles.id).offset(max(0, offset)).limit(max(1, min(limit, 100))).all(), query.count()


def attach(rows: list[AppFiles], record: AppRecords) -> None:
    for row in rows:
        row.record_id = record.id


def release(session: Session, record: AppRecords, keep: set[str]) -> None:
    """Delete the files of this record that its data no longer names."""
    gone = [r for r in session.query(AppFiles).filter(AppFiles.record_id == record.id).all() if str(r.id) not in keep]
    private_files.delete_files(session, gone)


def remove_for_owner(session: Session, workspace_id, *, account_id=None, user_id=None) -> None:
    """All of an owner's files in a workspace, bytes and rows."""
    query = session.query(AppFiles).filter(AppFiles.workspace_id == workspace_id)
    query = query.filter(AppFiles.owner_account_id == account_id) if account_id else query.filter(AppFiles.owner_user_id == user_id)
    private_files.delete_files(session, query.all())
