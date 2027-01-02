"""What a signed-in person keeps on the site: their own records, and taking their data away.

``/my/records`` works for every type (``?type=<slug>``); ``/my/<route>`` is the same thing under the friendly name a package gave
the type (``/my/projects``). The owner is the session's person, always."""

from types import SimpleNamespace

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import UUID4
from sqlalchemy.orm import Session
from starlette.datastructures import UploadFile as StarletteUploadFile

from marvin.db.db_setup import generate_session, release_connection
from marvin.db.models.app_users import AppFiles, AppRecords
from marvin.db.models.groups import Groups
from marvin.schemas.app_users import (
    ClaimRequest,
    ClaimResult,
    FileList,
    FileListItem,
    FileRead,
    PrivacyLine,
    RecordCreate,
    RecordIn,
    RecordList,
    RecordRead,
    SiteTypeField,
    SiteTypeInfo,
)
from marvin.schemas.response.responses import SuccessResponse
from marvin.services.app_users import events as site_events
from marvin.services.app_users import files, merge, private_files, records, service
from marvin.services.app_users.throttle import AppThrottle
from marvin.services.event_bus_service.event_bus_service import EventBusService
from marvin.services.security.login_throttle import Throttled

from .deps import app_context, app_principal

router = APIRouter(prefix="/{workspace_slug}", tags=["app-users records"])


def _read(session: Session, row) -> RecordRead:
    return RecordRead(id=row.id, type=records.type_slug(session, row), data=row.data_json, created_at=row.created_at, update_at=row.update_at)


def _list(session, principal, rtype, limit, offset) -> RecordList:
    rows, total = records.list_records(session, principal, rtype, limit, offset)
    return RecordList(items=[_read(session, r) for r in rows], total=total, limit=max(1, min(limit, records.MAX_PAGE)), offset=max(0, offset))


def _group(session: Session, principal) -> Groups:
    return session.get(Groups, principal.workspace_id)


def _saved(bus, session: Session, principal, row, *, created: bool) -> None:
    n_files = session.query(AppFiles).filter(AppFiles.record_id == row.id).count()
    site_events.record_saved(bus, _group(session, principal), row, records.type_slug(session, row), created=created, file_count=n_files)


def _snapshot(session: Session, row) -> SimpleNamespace:
    """What an event needs of a record that is about to be deleted."""
    return SimpleNamespace(
        id=row.id,
        owner_account_id=row.owner_account_id,
        owner_user_id=row.owner_user_id,
        size_bytes=row.size_bytes,
        slug=records.type_slug(session, row),
    )


@router.delete("/me", summary="Delete my account and everything I own")
def delete_me(
    principal: service.Principal = Depends(app_principal),
    session: Session = Depends(generate_session),
    bus: EventBusService = Depends(EventBusService.as_dependency),
) -> SuccessResponse:
    group = _group(session, principal)
    removed = (
        session.query(AppRecords).filter(AppRecords.workspace_id == principal.workspace_id, records.owner_column(principal) == principal.id).count()
    )
    records.delete_my_data(session, principal)
    if principal.kind == "account":
        site_events.deleted(bus, group, principal.id, records_removed=removed)
    return SuccessResponse(message="Your data has been deleted.")


# --- files ------------------------------------------------------------------------------------------------------------------


@router.post("/my/files", status_code=status.HTTP_201_CREATED, summary="Upload a private file for a kind of record")
async def upload_my_file(
    request: Request,
    type: str,
    principal: service.Principal = Depends(app_principal),
    session: Session = Depends(generate_session),
    bus: EventBusService = Depends(EventBusService.as_dependency),
) -> FileRead:
    """The body is not read until the person, the record type and the size are known: who is signed in and what this kind of record accepts
    are decided first, and a request that does not state its length, or states too much, is refused before anything is written. (A route
    that declared the file as a parameter would have its whole body parsed to disk before any of this ran.)"""
    rtype = records.type_for(session, principal.workspace_id, slug=type)
    if not (rtype.ownership_json or {}).get("files"):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This kind of record does not take files.")
    if "transfer-encoding" in request.headers:  # a chunked body has no length to hold the sender to
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Send the file with a Content-Length, not chunked.")
    length = request.headers.get("content-length")
    if length is None or not length.isdigit():
        raise HTTPException(status_code=status.HTTP_411_LENGTH_REQUIRED, detail="Send the file with its length.")
    if int(length) > files.max_bytes(rtype) + 64 * 1024:  # the multipart framing is a little over the file itself
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail=f"A file can be at most {files.max_bytes(rtype) // (1024 * 1024)} MB."
        )
    async with request.form(max_files=1, max_fields=4) as form:  # closed on every exit, so the spooled copy is removed
        upload = form.get("file")
        if not isinstance(upload, StarletteUploadFile):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Send one file in the form field 'file'.")
        row = await run_in_threadpool(files.upload, session, principal, rtype, upload, int(length))
    site_events.file_uploaded(bus, _group(session, principal), row)
    return FileRead(id=row.id, name=row.name, content_type=row.content_type, size_bytes=row.size_bytes, sha256=row.sha256)


@router.get("/my/files", summary="My files")
def list_my_files(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    principal: service.Principal = Depends(app_principal),
    session: Session = Depends(generate_session),
) -> FileList:
    rows, total = files.list_files(session, principal, limit, offset)
    items = [
        FileListItem(
            id=r.id, name=r.name, content_type=r.content_type, size_bytes=r.size_bytes, attached=r.record_id is not None, created_at=r.created_at
        )
        for r in rows
    ]
    return FileList(items=items, total=total, limit=limit, offset=offset)


@router.get("/my/types", summary="What this site lets me keep: each kind, where it lives and what it holds")
def my_types(principal: service.Principal = Depends(app_principal), session: Session = Depends(generate_session)) -> list[SiteTypeInfo]:
    out = []
    for t in session.query(records.AppRecordTypes).filter_by(group_id=principal.workspace_id):
        shown = (t.ownership_json or {}).get("display") or {}
        out.append(
            SiteTypeInfo(
                slug=t.slug,
                name=t.name,
                route=t.route,
                title=shown.get("title"),
                intro=shown.get("intro"),
                empty_text=shown.get("emptyText"),
                icon=shown.get("icon"),
                order=shown.get("order", 100),
                takes_files=bool((t.ownership_json or {}).get("files")),
                fields=[
                    SiteTypeField(
                        key=f["key"],
                        label=f.get("label"),
                        type=f["type"],
                        required=bool(f.get("required")),
                        options=f.get("options"),
                        help_text=f.get("helpText"),
                    )
                    for f in (t.schema_json or {}).get("fields", [])
                ],
            )
        )
    return sorted(out, key=lambda x: (x.order, x.name))


@router.get("/my/privacy", summary="What this site's administrators can see of what I save")
def my_privacy(principal: service.Principal = Depends(app_principal), session: Session = Depends(generate_session)) -> list[PrivacyLine]:
    lines = []
    for t in session.query(records.AppRecordTypes).filter_by(group_id=principal.workspace_id).order_by(records.AppRecordTypes.slug):
        mine = records._scoped(session, principal, t).count()
        shows = ["display name"] if (t.ownership_json or {}).get("adminLabel") else []
        lines.append(
            PrivacyLine(
                type=t.slug,
                name=t.name,
                workspace_admins_can_see=shows,
                note="Administrators see how many you have, how much space they use and when they changed"
                + (", and each one's display name." if shows else ".")
                + " They cannot open them on their screens, and they cannot read your files. A workflow an Administrator or Owner has written"
                " can read and change a record's fields, and add files to one, when you save or delete a record or upload a file;"
                " what it reads is kept in that workflow's run history.",
                count=mine,
            )
        )
    return lines


@router.get("/my/export", summary="Everything I have saved here, as one document")
def export_my_data(principal: service.Principal = Depends(app_principal), session: Session = Depends(generate_session)) -> dict:
    return records.export_mine(session, principal)


@router.get("/my/files/{file_id}", summary="Download one of my files")
def download_my_file(
    file_id: UUID4, principal: service.Principal = Depends(app_principal), session: Session = Depends(generate_session)
) -> FileResponse:
    row = files.get_file(session, principal, file_id)
    path = private_files.path_of(row.workspace_id, row.id)
    if path is None:
        raise records._not_found("File")
    media_type, headers = row.content_type, files.download_headers(row)
    release_connection(session)  # the body streams after this returns: the connection must not wait for a slow reader
    return FileResponse(path, media_type=media_type, headers=headers)


@router.delete("/my/files/{file_id}", summary="Delete one of my files that no record uses")
def delete_my_file(
    file_id: UUID4, principal: service.Principal = Depends(app_principal), session: Session = Depends(generate_session)
) -> SuccessResponse:
    files.delete_file(session, principal, file_id)
    return SuccessResponse(message="Deleted.")


# --- by type slug ------------------------------------------------------------------------------------------------------------


@router.get("/my/records", summary="My records of one type")
def list_my_records(
    type: str,
    limit: int = Query(20, ge=1, le=records.MAX_PAGE),
    offset: int = Query(0, ge=0),
    principal: service.Principal = Depends(app_principal),
    session: Session = Depends(generate_session),
) -> RecordList:
    return _list(session, principal, records.type_for(session, principal.workspace_id, slug=type), limit, offset)


@router.post("/my/records", status_code=status.HTTP_201_CREATED, summary="Save a record")
def create_my_record(
    body: RecordCreate,
    principal: service.Principal = Depends(app_principal),
    session: Session = Depends(generate_session),
    bus: EventBusService = Depends(EventBusService.as_dependency),
) -> RecordRead:
    rtype = records.type_for(session, principal.workspace_id, slug=body.type)
    row = records.create_record(session, principal, rtype, body.data)
    _saved(bus, session, principal, row, created=True)
    return _read(session, row)


@router.get("/my/records/{record_id}", summary="One of my records")
def get_my_record(
    record_id: UUID4, principal: service.Principal = Depends(app_principal), session: Session = Depends(generate_session)
) -> RecordRead:
    return _read(session, records.get_record(session, principal, record_id))


@router.patch("/my/records/{record_id}", summary="Change fields of one of my records")
def patch_my_record(
    record_id: UUID4,
    body: RecordIn,
    principal: service.Principal = Depends(app_principal),
    session: Session = Depends(generate_session),
    bus: EventBusService = Depends(EventBusService.as_dependency),
) -> RecordRead:
    row = records.update_record(session, principal, record_id, body.data)
    _saved(bus, session, principal, row, created=False)
    return _read(session, row)


@router.delete("/my/records/{record_id}", summary="Delete one of my records")
def delete_my_record(
    record_id: UUID4,
    principal: service.Principal = Depends(app_principal),
    session: Session = Depends(generate_session),
    bus: EventBusService = Depends(EventBusService.as_dependency),
) -> SuccessResponse:
    gone = _snapshot(session, records.get_record(session, principal, record_id))
    records.delete_record(session, principal, record_id)
    site_events.record_deleted(bus, _group(session, principal), gone, gone.slug)
    return SuccessResponse(message="Deleted.")


# --- by route: /my/projects --------------------------------------------------------------------------------------------------


@router.get("/my/{route}", summary="My records, under the type's own route")
def list_by_route(
    route: str,
    limit: int = Query(20, ge=1, le=records.MAX_PAGE),
    offset: int = Query(0, ge=0),
    principal: service.Principal = Depends(app_principal),
    session: Session = Depends(generate_session),
) -> RecordList:
    return _list(session, principal, records.type_for(session, principal.workspace_id, route=route), limit, offset)


@router.post("/my/{route}", status_code=status.HTTP_201_CREATED, summary="Save a record under the type's own route")
def create_by_route(
    route: str,
    body: RecordIn,
    principal: service.Principal = Depends(app_principal),
    session: Session = Depends(generate_session),
    bus: EventBusService = Depends(EventBusService.as_dependency),
) -> RecordRead:
    rtype = records.type_for(session, principal.workspace_id, route=route)
    row = records.create_record(session, principal, rtype, body.data)
    _saved(bus, session, principal, row, created=True)
    return _read(session, row)


@router.get("/my/{route}/{record_id}", summary="One of my records, under the type's own route")
def get_by_route(
    route: str, record_id: UUID4, principal: service.Principal = Depends(app_principal), session: Session = Depends(generate_session)
) -> RecordRead:
    rtype = records.type_for(session, principal.workspace_id, route=route)
    return _read(session, records.get_record(session, principal, record_id, rtype))


@router.patch("/my/{route}/{record_id}", summary="Change fields, under the type's own route")
def patch_by_route(
    route: str,
    record_id: UUID4,
    body: RecordIn,
    principal: service.Principal = Depends(app_principal),
    session: Session = Depends(generate_session),
    bus: EventBusService = Depends(EventBusService.as_dependency),
) -> RecordRead:
    rtype = records.type_for(session, principal.workspace_id, route=route)
    row = records.update_record(session, principal, record_id, body.data, rtype)
    _saved(bus, session, principal, row, created=False)
    return _read(session, row)


@router.delete("/my/{route}/{record_id}", summary="Delete one, under the type's own route")
def delete_by_route(
    route: str,
    record_id: UUID4,
    principal: service.Principal = Depends(app_principal),
    session: Session = Depends(generate_session),
    bus: EventBusService = Depends(EventBusService.as_dependency),
) -> SuccessResponse:
    rtype = records.type_for(session, principal.workspace_id, route=route)
    gone = _snapshot(session, records.get_record(session, principal, record_id, rtype))
    records.delete_record(session, principal, record_id, rtype)
    site_events.record_deleted(bus, _group(session, principal), gone, gone.slug)
    return SuccessResponse(message="Deleted.")


@router.post("/claim", summary="A member brings their old site account's records across")
def claim_site_account(
    body: ClaimRequest,
    context: tuple = Depends(app_context),
    principal: service.Principal = Depends(app_principal),
    session: Session = Depends(generate_session),
) -> ClaimResult:
    _client, group, _perms = context
    try:
        moved = merge.claim(session, group, principal, body.password, AppThrottle(session, group.id))
    except Throttled as e:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many attempts. Try again in {e.minutes} minute{'s' if e.minutes != 1 else ''}.",
            headers={"Retry-After": str(e.retry_after)},
        ) from None
    return ClaimResult(records_moved=moved)
