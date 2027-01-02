"""`record` step — a site person's own records and private files, for the person whose action started the run. No AI.

Three ops: `read` (the record's fields), `update` (fields merged over the record's, checked against its record type) and `attach_file`
(a workflow-made asset, or image bytes an earlier step returned, kept as a PRIVATE file on the record, served only to its owner through
`GET /my/files/{id}`). The asset is copied; the original stays where and as it is.

Who it acts for comes from the run's event, never from the step, and only from a site person's own record or file event
(`app_record_saved`, `app_record_deleted`, `app_file_uploaded`): the site account the event names (`$event.app_account_id`, stamped by
the person's own request and read back by a resumed run), or, for a workspace member using the site, the event's user, who is the
owner there. Any other run (another event, even one a person's action set off; a manual, scheduled or webhook run) has no person and
is refused before anything is read. The record and file services are the website's own,
called with that person as the principal, so the owner scoping, validation and limits are the same: another person's record is
"not found", exactly as the website answers.

It never makes anything public and sends no `app_record_saved` (so it never starts a workflow again).
"""

import base64
import binascii
import hashlib
import mimetypes
import uuid
from contextlib import contextmanager

from marvin.core.root_logger import get_logger

from ..matcher import interpolate
from .base import AutomationActionError, acting_role, register_action
from .entry import _STEP_REF, _resolved_map

logger = get_logger(__name__)

RECORD_OPS = ("read", "update", "attach_file")
# The events that name a person's own site data: the account they carry, or their user_id, is the owner (services/app_users/events.py).
# Only these give a run a person; an entry event's user_id is whoever edited something.
PERSON_EVENTS = ("app_record_saved", "app_record_deleted", "app_file_uploaded")
NO_PERSON = (
    "a record step acts only for the site person whose action started the run, and this run has none (a manual, scheduled, webhook or "
    "entry run): nothing was read or written"
)


@contextmanager
def _refusal(op: str):
    """The record services answer as the website does (HTTPException); a step says the same words as its failure."""
    from fastapi import HTTPException

    try:
        yield
    except HTTPException as e:
        raise AutomationActionError(f"record {op}: {e.detail}") from None


def _unexpected(op: str) -> AutomationActionError:
    """Anything but the website's own refusals (worded for people) stays in the server log: a step's error reaches the Event Log,
    webhooks and integrations. Call it inside the `except` block, so the log has the traceback."""
    logger.exception("record %s failed unexpectedly", op)
    return AutomationActionError(f"record {op}: failed unexpectedly; see the server log")


def _uuid(value) -> uuid.UUID | None:
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value)) if value not in (None, "") else None
    except ValueError:
        return None


def acting_person(session, group_id, context: dict):
    """The Principal of the person the run is for, or AutomationActionError. Read from the run's event, a site person's record or file
    event: the account it names, or else the member whose own data it is about. The ambient person (core/acting.py) must agree with the
    event when one is set."""
    from marvin.core.acting import current_app_account
    from marvin.services.app_users.service import principal_without_session

    event = context.get("event") or {}
    if event.get("event_type") not in PERSON_EVENTS:
        raise AutomationActionError(NO_PERSON)
    account_id = _uuid(event.get("app_account_id"))
    ambient = current_app_account.get()
    if ambient is not None and ambient != account_id:
        raise AutomationActionError("a record step found two different people for this run; nothing was read or written")
    user_id = _uuid(event.get("user_id")) if account_id is None else None
    if account_id is None and user_id is None:
        raise AutomationActionError(NO_PERSON)
    principal = principal_without_session(session, group_id, account_id=account_id, user_id=user_id)
    if principal is None:
        raise AutomationActionError("the person this run is for no longer has an active account or membership here: nothing was read or written")
    return principal


@register_action("record")
def run_record(session, group_id, action: dict, context: dict, *, user_id=None, authorizer_role=None, dry_run=False) -> dict:
    from ..authz import RECORD_MIN_ROLE, require_role

    op = action.get("op")
    if op not in RECORD_OPS:
        raise AutomationActionError(f"a record step needs op: {', '.join(RECORD_OPS)}")
    require_role(acting_role(authorizer_role), RECORD_MIN_ROLE, f"record {op}")
    principal = acting_person(session, group_id, context)
    found = _record(session, principal, action, context, op, dry_run)
    if isinstance(found, dict):
        return found  # a dry run naming a record an earlier step would give
    row, rtype = found
    if op == "read":
        return _read(row, rtype, dry_run)
    if op == "update":
        return _update(session, principal, row, action, context, dry_run)
    return _attach_file(session, group_id, principal, row, rtype, action, context, dry_run)


def _record(session, principal, action: dict, context: dict, op: str, dry_run: bool):
    """The record the step acts on, owner-scoped: `record` (an id or a template), else the record the run's event is about. Anything that
    is not this person's own record (someone else's, another workspace's, a made-up or malformed id) is the website's "Record not found"."""
    from marvin.db.models.app_users import AppRecordTypes
    from marvin.services.app_users import records

    raw = action.get("record")
    if raw in (None, ""):
        event = context.get("event") or {}
        ref = event.get("entity_id") if event.get("entity_type") == "app_record" else None
        if not ref:
            raise AutomationActionError(
                f"record {op}: this run was not started by a saved record; name one with `record` (an id or a template such as ${{event.record_id}})"
            )
    else:
        ref = interpolate(raw, context)
        if dry_run and ref in (None, "") and isinstance(raw, str) and _STEP_REF.search(raw):
            return {"dry_run": True, "kind": "record", "op": op, "record_id": f"‹{raw.strip()}›", "note": "the record comes from an earlier step"}
    slug = interpolate(action.get("type"), context) if action.get("type") else None
    with _refusal(op):
        rtype = records.type_for(session, principal.workspace_id, slug=str(slug)) if slug else None
        record_id = _uuid(ref)
        if record_id is None:
            raise records._not_found()
        row = records.get_record(session, principal, record_id, rtype)
    return row, rtype or session.get(AppRecordTypes, row.record_type_id)


def _stamp(value) -> str | None:
    return value.isoformat() if value is not None else None


def _read(row, rtype, dry_run: bool) -> dict:
    out = {"record_id": str(row.id), "type": rtype.slug, "created_at": _stamp(row.created_at), "updated_at": _stamp(row.update_at)}
    if dry_run:  # a preview names the fields it would read, never their contents
        return {"dry_run": True, "kind": "record", "op": "read", **out, "fields": sorted(row.data_json or {})}
    return {**out, "data": dict(row.data_json or {})}


def _empty(value) -> bool:
    return value is None or (isinstance(value, str | list | dict) and not value)


def _update(session, principal, row, action: dict, context: dict, dry_run: bool) -> dict:
    """Merge `data` over the record's fields (a key given replaces that field; the others stay), checked as the website checks a change.
    A value that resolved to nothing (None, "", an empty list or object) is dropped, never taken as "remove this field": the step can't
    clear a field, or delete a person's files through one. A merge that changes nothing writes nothing."""
    from marvin.services.app_users import records

    patch = _resolved_map(action, "data", context, dry_run)
    if not isinstance(patch, dict) or not patch:
        raise AutomationActionError("record update needs `data`: the record type's field keys and their new values")
    patch = {k: v for k, v in patch.items() if not _empty(v)}
    if not patch:
        raise AutomationActionError("record update: every value in `data` resolved to empty; nothing was changed")
    if dry_run:
        previewed = any(isinstance(v, str) and v.startswith("‹") for v in patch.values())
        if not previewed:  # a value an earlier step would give can't be checked until it exists
            with _refusal("update"):
                records.check_change(session, principal, row, patch)
        return {"dry_run": True, "kind": "record", "op": "update", "record_id": str(row.id), "would_merge": patch}
    before = dict(row.data_json or {})
    try:
        with _refusal("update"):
            change = records.check_change(session, principal, row, patch)
        changed = sorted(k for k in change.data.keys() | before.keys() if change.data.get(k) != before.get(k))
        if not changed:
            return {"record_id": str(row.id), "data": change.data, "changed": []}
        records.apply_change(session, row, change)
        session.commit()
    except AutomationActionError:
        session.rollback()  # a refused change leaves the record (and the run's session) as it was
        raise
    except Exception as e:
        session.rollback()
        raise _unexpected("update") from e
    return {"record_id": str(row.id), "data": dict(row.data_json or {}), "changed": changed}


def _file_field(rtype, key: str) -> dict:
    from marvin.services.app_users.record_types import FILE_FIELD_TYPES

    fields = (rtype.schema_json or {}).get("fields", [])
    field = next((f for f in fields if f.get("key") == key), None)
    if field is None or field.get("type") not in FILE_FIELD_TYPES:
        names = ", ".join(f["key"] for f in fields if f.get("type") in FILE_FIELD_TYPES) or "none: this kind of record does not take files"
        raise AutomationActionError(f"record attach_file: “{key}” is not a file field of {rtype.slug} (its file fields: {names})")
    return field


def _attach_file(session, group_id, principal, row, rtype, action: dict, context: dict, dry_run: bool) -> dict:
    """Copy the bytes of `source` (an asset) or `image_b64` into the person's private files, under every rule an upload has, and name the
    file in the record's `field` (an asset field takes it in place of the file it had, which goes; an asset-list field adds it). One
    commit for the file and the record: if anything fails, neither is kept and the bytes are removed."""
    from marvin.db.models.app_users import AppFiles
    from marvin.services.app_users import files, records

    key = str(interpolate(action.get("field"), context) or "").strip()
    field = _file_field(rtype, key)
    picked = _source(session, group_id, rtype, action, context, dry_run)
    if picked is None:  # a dry run: the bytes come from a step that only previewed
        return {
            "dry_run": True,
            "kind": "record",
            "op": "attach_file",
            "record_id": str(row.id),
            "field": key,
            "note": "the file comes from an earlier step",
        }
    name, content_type, size, load = picked
    with _refusal("attach_file"):
        files.check_accepts(rtype, content_type)
        limit = files.max_bytes(rtype)
        if size > limit:
            raise AutomationActionError(f"record attach_file: a file can be at most {limit // (1024 * 1024)} MB here; this one is {size} bytes")
        room = files.room_for(session, principal, rtype)
        if size > room:
            raise AutomationActionError("record attach_file: that file would use more than the person's file space")
    if dry_run:
        out = {"record_id": str(row.id), "field": key, "name": name, "content_type": content_type, "size_bytes": size}
        return {"dry_run": True, "kind": "record", "op": "attach_file", **out}
    data = load()
    current = (row.data_json or {}).get(key)
    held = [current] if isinstance(current, str) else [v for v in current or [] if isinstance(v, str)]
    digest = hashlib.sha256(data).hexdigest()
    same = [_uuid(v) for v in held if _uuid(v)]
    kept = session.query(AppFiles).filter(AppFiles.record_id == row.id, AppFiles.sha256 == digest, AppFiles.id.in_(same)).first() if same else None
    if kept is not None:  # the same bytes are already in this field (the same event handled twice): nothing new is kept
        return _file_output(kept, row, key, created=False)
    try:
        with _refusal("attach_file"):
            made = files.store(session, principal, rtype, iter([data]), name=name, content_type=content_type)
            value = str(made.id) if field.get("type") == "asset" else [*held, str(made.id)]
            records.apply_change(session, row, records.check_change(session, principal, row, {key: value}))
        session.commit()
    except AutomationActionError:
        session.rollback()  # the file row goes with the transaction, and its bytes with the rollback (private_files.remove_on_rollback)
        raise
    except Exception as e:
        session.rollback()
        raise _unexpected("attach_file") from e
    return _file_output(made, row, key, created=True)


def _file_output(file_row, row, key: str, *, created: bool) -> dict:
    return {
        "file_id": str(file_row.id),
        "name": file_row.name,
        "size_bytes": file_row.size_bytes,
        "content_type": file_row.content_type,
        "record_id": str(row.id),
        "field": key,
        "created": created,
    }


def _made_in_this_run(session, group_id, raw, context: dict):
    """The asset `source` names, only when an earlier step of this run made it: a library asset whose id is in a step's output and whose
    lineage (media.run_lineage, kept on every asset a step makes) carries this run's correlation id. The id alone is not enough, since a
    read step's output holds whatever the person typed. Anything else (an Ask or Playbook file, any other upload, an asset another run
    made, whatever a record's field or the event names) is "not found", without saying why: a person who fills a field the author
    templated into `source` can't copy an internal file into their own files."""
    from marvin.services.assets.scope import LIBRARY
    from marvin.services.event_bus_service.correlation import current_correlation_id

    from .media import resolve_source

    not_found = AutomationActionError("record attach_file: Asset not found.")
    try:
        asset = resolve_source(session, group_id, raw, context)
    except AutomationActionError:
        raise not_found from None
    run = (context.get("event") or {}).get("correlation_id") or current_correlation_id.get()
    made_by = (asset.metadata_json or {}).get("correlation_id") if isinstance(asset.metadata_json, dict) else None
    if getattr(asset, "scope", LIBRARY) != LIBRARY or not run or made_by != run or str(asset.id).lower() not in _ids_in(context.get("steps") or {}):
        raise not_found
    return asset


def _ids_in(value) -> set[str]:
    """Every string (and UUID) anywhere in the run's step outputs, lower-cased: what "an earlier step made it" is checked against."""
    found: set[str] = set()
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            stack.extend(item.values())
        elif isinstance(item, list | tuple):
            stack.extend(item)
        elif isinstance(item, str | uuid.UUID):
            found.add(str(item).lower())
    return found


def _source(session, group_id, rtype, action: dict, context: dict, dry_run: bool):
    """(name, content_type, size, load) for the bytes to keep, or None in a dry run whose bytes an earlier step would make. `load` reads
    them only once every check has passed, so a file that is too large is never read into memory."""
    from marvin.services.app_users import files

    name = interpolate(action.get("name"), context) if action.get("name") else None
    name = str(name).strip() if name not in (None, "") else None
    if action.get("source") not in (None, ""):
        raw = action["source"]
        resolved = interpolate(raw, context)
        if dry_run and resolved in (None, "") and isinstance(raw, str) and _STEP_REF.search(raw):
            return None
        asset = _made_in_this_run(session, group_id, raw, context)
        content_type = files.clean_content_type(asset.mime_type)
        from .media import _read_bytes

        return name or asset.filename or asset.name, content_type, int(asset.file_size or 0), lambda: _read_bytes(session, group_id, asset)
    raw = action.get("image_b64")
    encoded = interpolate(raw, context) if raw not in (None, "") else None
    if encoded in (None, ""):
        if dry_run and isinstance(raw, str) and _STEP_REF.search(raw):
            return None
        raise AutomationActionError(
            "record attach_file needs `source` (an asset id or slug, or a template to one) or `image_b64` with `content_type`"
        )
    encoded = str(encoded).strip()
    declared = interpolate(action.get("content_type"), context) if action.get("content_type") else None
    if encoded.startswith("data:") and "," in encoded:  # a data URI carries its own type
        head, encoded = encoded.split(",", 1)
        declared = declared or head[5:].split(";")[0]
    if not declared:
        raise AutomationActionError("record attach_file: image_b64 needs `content_type` (for example image/png)")
    content_type = files.clean_content_type(str(declared))
    limit = files.max_bytes(rtype)
    if len(encoded) > (limit // 3 + 1) * 4:  # refused before decoding: never hold more than the largest file allowed
        raise AutomationActionError(f"record attach_file: a file can be at most {limit // (1024 * 1024)} MB here")
    try:
        data = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise AutomationActionError("record attach_file: image_b64 is not valid base64") from None
    if not data:
        raise AutomationActionError("record attach_file: image_b64 is empty")
    extension = mimetypes.guess_extension(content_type) or ""
    return name or f"image{extension}", content_type, len(data), lambda: data
