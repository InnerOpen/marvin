"""What a signed-in person keeps on the site: their own records, and taking their data away.

``/my/records`` works for every type (``?type=<slug>``); ``/my/<route>`` is the same thing under the friendly name a package gave
the type (``/my/projects``). The owner is the session's person, always."""

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import UUID4
from sqlalchemy.orm import Session
from starlette.datastructures import UploadFile as StarletteUploadFile

from marvin.db.db_setup import generate_session
from marvin.schemas.app_users import ClaimRequest, ClaimResult, FileList, FileListItem, FileRead, RecordCreate, RecordIn, RecordList, RecordRead
from marvin.schemas.response.responses import SuccessResponse
from marvin.services.app_users import files, merge, private_files, records, service
from marvin.services.app_users.throttle import AppThrottle
from marvin.services.security.login_throttle import Throttled

from .deps import app_context, app_principal

router = APIRouter(prefix="/{workspace_slug}", tags=["app-users records"])


def _read(session: Session, row) -> RecordRead:
    return RecordRead(id=row.id, type=records.type_slug(session, row), data=row.data_json, created_at=row.created_at, update_at=row.update_at)


def _list(session, principal, rtype, limit, offset) -> RecordList:
    rows, total = records.list_records(session, principal, rtype, limit, offset)
    return RecordList(items=[_read(session, r) for r in rows], total=total, limit=max(1, min(limit, records.MAX_PAGE)), offset=max(0, offset))


@router.delete("/me", summary="Delete my account and everything I own")
def delete_me(principal: service.Principal = Depends(app_principal), session: Session = Depends(generate_session)) -> SuccessResponse:
    records.delete_my_data(session, principal)
    return SuccessResponse(message="Your data has been deleted.")


# --- files ------------------------------------------------------------------------------------------------------------------


@router.post("/my/files", status_code=status.HTTP_201_CREATED, summary="Upload a private file for a kind of record")
async def upload_my_file(
    request: Request,
    type: str,
    principal: service.Principal = Depends(app_principal),
    session: Session = Depends(generate_session),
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
    return FileResponse(path, media_type=row.content_type, headers=files.download_headers(row))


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
    body: RecordCreate, principal: service.Principal = Depends(app_principal), session: Session = Depends(generate_session)
) -> RecordRead:
    rtype = records.type_for(session, principal.workspace_id, slug=body.type)
    return _read(session, records.create_record(session, principal, rtype, body.data))


@router.get("/my/records/{record_id}", summary="One of my records")
def get_my_record(
    record_id: UUID4, principal: service.Principal = Depends(app_principal), session: Session = Depends(generate_session)
) -> RecordRead:
    return _read(session, records.get_record(session, principal, record_id))


@router.patch("/my/records/{record_id}", summary="Change fields of one of my records")
def patch_my_record(
    record_id: UUID4, body: RecordIn, principal: service.Principal = Depends(app_principal), session: Session = Depends(generate_session)
) -> RecordRead:
    return _read(session, records.update_record(session, principal, record_id, body.data))


@router.delete("/my/records/{record_id}", summary="Delete one of my records")
def delete_my_record(
    record_id: UUID4, principal: service.Principal = Depends(app_principal), session: Session = Depends(generate_session)
) -> SuccessResponse:
    records.delete_record(session, principal, record_id)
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
    route: str, body: RecordIn, principal: service.Principal = Depends(app_principal), session: Session = Depends(generate_session)
) -> RecordRead:
    rtype = records.type_for(session, principal.workspace_id, route=route)
    return _read(session, records.create_record(session, principal, rtype, body.data))


@router.get("/my/{route}/{record_id}", summary="One of my records, under the type's own route")
def get_by_route(
    route: str, record_id: UUID4, principal: service.Principal = Depends(app_principal), session: Session = Depends(generate_session)
) -> RecordRead:
    rtype = records.type_for(session, principal.workspace_id, route=route)
    return _read(session, records.get_record(session, principal, record_id, rtype))


@router.patch("/my/{route}/{record_id}", summary="Change fields, under the type's own route")
def patch_by_route(
    route: str, record_id: UUID4, body: RecordIn, principal: service.Principal = Depends(app_principal), session: Session = Depends(generate_session)
) -> RecordRead:
    rtype = records.type_for(session, principal.workspace_id, route=route)
    return _read(session, records.update_record(session, principal, record_id, body.data, rtype))


@router.delete("/my/{route}/{record_id}", summary="Delete one, under the type's own route")
def delete_by_route(
    route: str, record_id: UUID4, principal: service.Principal = Depends(app_principal), session: Session = Depends(generate_session)
) -> SuccessResponse:
    rtype = records.type_for(session, principal.workspace_id, route=route)
    records.delete_record(session, principal, record_id, rtype)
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
