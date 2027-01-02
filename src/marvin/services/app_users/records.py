"""The records people keep on a site: save, list, read, change, delete, and take away.

Every query names the workspace, the type and the **owner** inside the query itself, so another person's record is simply not found
(404, never 403: a guessed id says nothing about whether it exists). The owner always comes from the session, never from the request.
Admins use ``inventory`` and ``delete_account_data`` only: counts and dates, and removal; nothing here returns another person's contents.
"""

from __future__ import annotations

import json
from typing import Any, NamedTuple

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from marvin.db.models.app_users import AppAccounts, AppAccountTokens, AppFiles, AppRecords, AppRecordTypes, AppSessions
from marvin.db.models.users.users import Users
from marvin.db.models.users.workspace_members import WorkspaceMembers
from marvin.schemas.platform.entry_type_schema import EntryTypeSchemaDefinition
from marvin.services.content_validator import ContentValidationError, validate_entry_content
from marvin.services.platform_policy import site_users

from . import files
from .record_types import DEFAULT_MAX_RECORDS, HARD_MAX_RECORD_BYTES, MAX_ACCOUNT_RECORD_BYTES
from .service import Principal

MAX_PAGE = 100


def _not_found(what: str = "Record") -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{what} not found.")


def owner_column(principal: Principal):
    return AppRecords.owner_account_id if principal.kind == "account" else AppRecords.owner_user_id


def _owner_values(principal: Principal) -> dict:
    return {"owner_account_id": principal.id} if principal.kind == "account" else {"owner_user_id": principal.id}


def type_for(session: Session, workspace_id, *, slug: str | None = None, route: str | None = None) -> AppRecordTypes:
    query = session.query(AppRecordTypes).filter_by(group_id=workspace_id)
    row = (query.filter_by(slug=slug) if slug is not None else query.filter_by(route=route)).one_or_none()
    if row is None:
        raise _not_found("Record type")
    return row


def _scoped(session: Session, principal: Principal, rtype: AppRecordTypes | None = None):
    query = session.query(AppRecords).filter(AppRecords.workspace_id == principal.workspace_id, owner_column(principal) == principal.id)
    return query.filter(AppRecords.record_type_id == rtype.id) if rtype is not None else query


def _check_data(rtype: AppRecordTypes, data: Any) -> int:
    """The size of the data once it is valid. 422 when it is not a fit for the type."""
    if not isinstance(data, dict):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="data must be an object.")
    fields = (rtype.schema_json or {}).get("fields", [])
    if unknown := sorted(set(data) - {f["key"] for f in fields}):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Not a field of this record: {', '.join(unknown)}.")
    try:
        validate_entry_content(EntryTypeSchemaDefinition.model_validate({"fields": fields}), data)
    except ContentValidationError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from None
    size = len(json.dumps(data, separators=(",", ":")).encode())
    cap = min((rtype.ownership_json or {}).get("limits", {}).get("maxRecordBytes", HARD_MAX_RECORD_BYTES), HARD_MAX_RECORD_BYTES)
    if size > cap:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail=f"A record of this kind can hold at most {cap} bytes.")
    return size


def _check_room(session: Session, principal: Principal, extra: int) -> None:
    """One person's record data on a site is capped in total, whatever the types: the database is shared by everyone."""
    if extra <= 0:
        return
    used = (
        session.query(func.coalesce(func.sum(AppRecords.size_bytes), 0))
        .filter(AppRecords.workspace_id == principal.workspace_id, owner_column(principal) == principal.id)
        .scalar()
    )
    if int(used) + extra > MAX_ACCOUNT_RECORD_BYTES:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="You have used all of your space for saved records.")


def list_records(session: Session, principal: Principal, rtype: AppRecordTypes, limit: int, offset: int) -> tuple[list[AppRecords], int]:
    limit = max(1, min(limit, MAX_PAGE))
    query = _scoped(session, principal, rtype)
    total = query.count()
    rows = query.order_by(AppRecords.created_at.desc(), AppRecords.id).offset(max(0, offset)).limit(limit).all()
    return rows, total


def create_record(session: Session, principal: Principal, rtype: AppRecordTypes, data: Any) -> AppRecords:
    data = files.canonicalize(rtype, data) if isinstance(data, dict) else data
    size = _check_data(rtype, data)
    asked = (rtype.ownership_json or {}).get("limits", {}).get("maxRecordsPerAccount", DEFAULT_MAX_RECORDS)
    cap = min(asked, site_users().max_records_per_type)  # what the package asks for, never more than Marvin allows
    if _scoped(session, principal, rtype).count() >= cap:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"You have reached the limit of {cap} for this kind of record.")
    _check_room(session, principal, size)
    named = files.check_usable(session, principal, files.file_ids(rtype, data), rtype)
    row = AppRecords(
        session=session, workspace_id=principal.workspace_id, record_type_id=rtype.id, data_json=data, size_bytes=size, **_owner_values(principal)
    )
    session.add(row)
    session.flush()
    files.attach(named, row)
    session.commit()
    return row


def get_record(session: Session, principal: Principal, record_id, rtype: AppRecordTypes | None = None) -> AppRecords:
    row = _scoped(session, principal, rtype).filter(AppRecords.id == record_id).one_or_none()
    if row is None:
        raise _not_found()
    return row


class RecordChange(NamedTuple):
    """A change to one record that has passed every check, ready for ``apply_change``."""

    data: dict
    size: int
    keep: set[str]  # the file ids the record names afterwards
    named: list[AppFiles]  # their rows, to attach


def check_change(session: Session, principal: Principal, row: AppRecords, data: Any) -> RecordChange:
    """The fields given merged over the record's own (a key given as None is removed), checked as a whole: the type's fields, its size, the
    person's room, and the files it names (their own, free or already this record's). Changes nothing, so a dry run can ask it too."""
    if not isinstance(data, dict):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="data must be an object.")
    merged = {**(row.data_json or {}), **data}
    merged = {k: v for k, v in merged.items() if v is not None}
    record_type = session.get(AppRecordTypes, row.record_type_id)
    merged = files.canonicalize(record_type, merged)
    size = _check_data(record_type, merged)
    _check_room(session, principal, size - (row.size_bytes or 0))
    keep = files.file_ids(record_type, merged)
    return RecordChange(merged, size, keep, files.check_usable(session, principal, keep, record_type, record_id=row.id))


def apply_change(session: Session, row: AppRecords, change: RecordChange) -> None:
    """Write a checked change into the record; the caller commits."""
    files.attach(change.named, row)
    files.release(session, row, change.keep)  # a file this record no longer names goes, bytes and all
    row.size_bytes = change.size
    row.data_json = change.data


def update_record(session: Session, principal: Principal, record_id, data: Any, rtype: AppRecordTypes | None = None) -> AppRecords:
    """Change the fields given; the rest stay. The result is checked as a whole before anything is written."""
    row = get_record(session, principal, record_id, rtype)
    apply_change(session, row, check_change(session, principal, row, data))
    session.commit()
    return row


def delete_record(session: Session, principal: Principal, record_id, rtype: AppRecordTypes | None = None) -> None:
    row = get_record(session, principal, record_id, rtype)
    files.release(session, row, set())
    session.delete(row)
    session.commit()


def type_slug(session: Session, row: AppRecords) -> str:
    return session.get(AppRecordTypes, row.record_type_id).slug


def delete_my_data(session: Session, principal: Principal) -> None:
    """Take a person's data away. An account is removed with everything it owns and every sign-in; a member using the site loses their
    records here, and their Marvin account is theirs to manage in Marvin."""
    if principal.kind == "account":
        files.remove_for_owner(session, principal.workspace_id, account_id=principal.id)
    else:
        files.remove_for_owner(session, principal.workspace_id, user_id=principal.id)
    _scoped(session, principal).delete(synchronize_session=False)
    if principal.kind == "account":
        _remove_account(session, principal.id)
    else:
        session.query(AppSessions).filter(AppSessions.user_id == principal.id, AppSessions.workspace_id == principal.workspace_id).delete(
            synchronize_session=False
        )
    session.commit()


def _remove_account(session: Session, account_id) -> None:
    from marvin.db.models.app_users import attribution

    attribution.clear(session, account_id)
    session.query(AppRecords).filter(AppRecords.owner_account_id == account_id).delete(synchronize_session=False)
    session.query(AppSessions).filter(AppSessions.account_id == account_id).delete(synchronize_session=False)
    session.query(AppAccountTokens).filter(AppAccountTokens.account_id == account_id).delete(synchronize_session=False)
    session.query(AppAccounts).filter(AppAccounts.id == account_id).delete(synchronize_session=False)


# --- what an admin may do: count, and remove -----------------------------------------------------------------------------


def _file_totals(session: Session, workspace_id, **owner) -> dict:
    query = session.query(func.count(AppFiles.id), func.coalesce(func.sum(AppFiles.size_bytes), 0)).filter(AppFiles.workspace_id == workspace_id)
    count, size = query.filter_by(**owner).one()
    return {"count": int(count), "bytes": int(size)}


def inventory(session: Session, workspace_id, account_id) -> dict:
    """What an account has saved: per record type the count, bytes and first and last dates, and its files in total. Never the data."""
    exists = session.query(AppAccounts.id).filter_by(id=account_id, workspace_id=workspace_id).one_or_none()
    if exists is None:
        raise _not_found("Account")
    rows = (
        session.query(
            AppRecordTypes.slug,
            func.count(AppRecords.id),
            func.coalesce(func.sum(AppRecords.size_bytes), 0),
            func.min(AppRecords.created_at),
            func.max(AppRecords.update_at),
        )
        .join(AppRecords, AppRecords.record_type_id == AppRecordTypes.id)
        .filter(AppRecords.workspace_id == workspace_id, AppRecords.owner_account_id == account_id)
        .group_by(AppRecordTypes.slug)
        .all()
    )
    records = [
        {"recordType": slug, "count": count, "bytes": int(size), "firstSaved": first, "lastChanged": last} for slug, count, size, first, last in rows
    ]
    return {"records": records, "files": _file_totals(session, workspace_id, owner_account_id=account_id)}


def delete_account_data(session: Session, workspace_id, account_id) -> None:
    """An admin removes an account and everything it owns, without opening any of it."""
    if session.query(AppAccounts.id).filter_by(id=account_id, workspace_id=workspace_id).one_or_none() is None:
        raise _not_found("Account")
    files.remove_for_owner(session, workspace_id, account_id=account_id)
    _remove_account(session, account_id)
    session.commit()


def former_members(session: Session, workspace_id) -> list[dict]:
    """Marvin users who still own records or files here but are no longer members (they cannot sign in to delete them): counts only."""
    member_ids = session.query(WorkspaceMembers.user_id).filter(WorkspaceMembers.group_id == workspace_id)
    owners = {
        uid
        for model in (AppRecords, AppFiles)
        for (uid,) in session.query(model.owner_user_id)
        .filter(model.workspace_id == workspace_id, model.owner_user_id.isnot(None), model.owner_user_id.notin_(member_ids))
        .distinct()
    }
    lines = []
    for uid in sorted(owners, key=str):
        user = session.get(Users, uid)
        lines.append(
            {
                "userId": uid,
                "email": user.email if user else None,
                "records": session.query(AppRecords).filter_by(workspace_id=workspace_id, owner_user_id=uid).count(),
                "files": _file_totals(session, workspace_id, owner_user_id=uid),
            }
        )
    return lines


def delete_former_member_data(session: Session, workspace_id, user_id) -> None:
    """Remove what a former member left here. A current member's data is theirs to delete, not an admin's."""
    if session.query(WorkspaceMembers.id).filter_by(group_id=workspace_id, user_id=user_id).first() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="That person is still a member; they delete their own data.")
    files.remove_for_owner(session, workspace_id, user_id=user_id)
    session.query(AppRecords).filter_by(workspace_id=workspace_id, owner_user_id=user_id).delete(synchronize_session=False)
    session.commit()


def export_mine(session: Session, principal: Principal) -> dict:
    """Everything a person has saved here, as one document: their records in full and their files' details (the bytes download one by one)."""
    rows = _scoped(session, principal).order_by(AppRecords.created_at, AppRecords.id).all()
    names = {t.id: t.slug for t in session.query(AppRecordTypes).filter_by(group_id=principal.workspace_id)}
    mine = files._owned(session, principal).order_by(AppFiles.created_at, AppFiles.id).all()
    account = session.get(AppAccounts, principal.id) if principal.kind == "account" else None
    return {
        "email": principal.email,
        "account": {
            "email": principal.email,
            "fullName": principal.full_name,
            "signedUpAt": account.created_at if account else None,
            "lastSignInAt": account.last_sign_in_at if account else None,
        },
        "records": [
            {"id": str(r.id), "type": names.get(r.record_type_id), "data": r.data_json, "createdAt": r.created_at, "updatedAt": r.update_at}
            for r in rows
        ],
        "files": [{"id": str(f.id), "name": f.name, "contentType": f.content_type, "sizeBytes": f.size_bytes, "sha256": f.sha256} for f in mine],
    }
