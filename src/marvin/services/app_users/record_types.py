"""Record types a package declares (blueprint kind ``record_type``): what people own on a workspace's site, and who may see it.

A record type is entry-shaped (``schema_json.fields``, checked by the entry validator) plus an ``ownership`` block. What a package
may say is deliberately narrow, and an update to an installed package never widens it:
- ``visibility`` is ``private`` (only the owner; ``workspace`` is refused until something implements it); a type that is public or publishable
  is refused, so a package cannot make private data public;
- ``adminLabel`` may name one text field as the record's display name, which workspace Admins then see in lists (a project's name). Nothing else
  inside a record is shown to them, and the person can see exactly what is shown (``GET /my/privacy``);
- ``inExport`` and ``inDeleteMyData`` can only be true (a person can always take their data and delete it);
- scalar fields, and file fields (``asset``, ``asset-list``) that hold the person's own private files, only when ``ownership.files`` says
  which types and sizes. Resource and embed fields are refused.
"""

from __future__ import annotations

import re

from marvin.db.models.app_users import AppRecordTypes
from marvin.schemas.platform.blueprints import BlueprintApplyResult

RESERVED_ROUTES = frozenset({"records", "files", "export", "me", "sign-in", "sign-out", "refresh", "claim", "privacy", "types"})
ALLOWED_FIELD_TYPES = frozenset({"text", "textarea", "markdown", "number", "boolean", "select", "date", "datetime", "json"})
FILE_FIELD_TYPES = frozenset({"asset", "asset-list"})  # a person's own files (see files.py); only with ownership.files
_OWNERSHIP_KEYS = frozenset({"visibility", "route", "limits", "sharing", "showcase", "files", "inExport", "inDeleteMyData", "adminLabel"})
_LIMIT_KEYS = frozenset({"maxRecordsPerAccount", "maxRecordBytes", "maxStorageMbPerAccount"})
_FILE_KEYS = frozenset({"types", "maxSizeMb"})
_LIMIT_MAX = {"maxRecordsPerAccount": 10_000, "maxRecordBytes": 256 * 1024, "maxStorageMbPerAccount": 10_240}
_ROUTE = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
_MIME = re.compile(r"^[a-z0-9.+-]+/([a-z0-9.+-]+|\*)$")
VISIBILITIES = ("private",)  # "workspace" returns when something implements what it would mean

DEFAULT_MAX_RECORDS = 1000
MAX_ACCOUNT_RECORD_BYTES = 50 * 1024 * 1024  # all of one person's record data on a site, across every type (files are counted apart)
DEFAULT_MAX_FILE_MB = 25
MAX_FILE_MB = 100
DEFAULT_MAX_STORAGE_MB = 500
HARD_MAX_RECORD_BYTES = 256 * 1024


def payload_problem(payload: dict, slug: str) -> str | None:
    """Why this record type cannot be installed, or None. One sentence, for the person installing the package."""
    if not isinstance(payload.get("name"), str) or not payload["name"].strip():
        return "a record_type blueprint needs payload.name"
    schema = payload.get("schema_json")
    fields = schema.get("fields") if isinstance(schema, dict) else None
    if not isinstance(fields, list) or not fields:
        return "a record_type blueprint needs payload.schema_json.fields, a non-empty list"
    for field in fields:
        kind = field.get("type") if isinstance(field, dict) else None
        if kind not in ALLOWED_FIELD_TYPES | FILE_FIELD_TYPES:
            allowed = ", ".join(sorted(ALLOWED_FIELD_TYPES | FILE_FIELD_TYPES))
            return f"record type '{slug}': field type {kind!r} is not allowed (relations and embeds are not supported); use {allowed}"
    try:
        from marvin.schemas.platform.entry_type_schema import EntryTypeSchemaDefinition

        EntryTypeSchemaDefinition.model_validate({"fields": fields})
    except Exception as e:  # noqa: BLE001 - the validator's own message is what the author needs
        return f"record type '{slug}': the fields are not valid: {e}"

    if (problem := _display_problem(payload.get("display"), slug)) is not None:
        return problem

    ownership = payload.get("ownership")
    if not isinstance(ownership, dict):
        return f"record type '{slug}' needs an ownership block saying who may see its records"
    if unknown := sorted(set(ownership) - _OWNERSHIP_KEYS):
        return f"record type '{slug}': unknown ownership keys {unknown}"
    if ownership.get("visibility") not in VISIBILITIES:
        return f"record type '{slug}': ownership.visibility must be one of {', '.join(VISIBILITIES)}"
    for key in ("inExport", "inDeleteMyData"):
        if key in ownership and ownership[key] is not True:
            return f"record type '{slug}': ownership.{key} can only be true; a person can always take and delete their data"
    route = ownership.get("route", slug)
    if not isinstance(route, str) or not _ROUTE.match(route) or route in RESERVED_ROUTES:
        reserved = ", ".join(sorted(RESERVED_ROUTES))
        return f"record type '{slug}': route {route!r} must be lower-case letters, digits and dashes, and not one of {reserved}"
    label = ownership.get("adminLabel")
    if label is not None:
        named = next((f for f in fields if isinstance(f, dict) and f.get("key") == label), None)
        if named is None or named.get("type") != "text":
            return f"record type '{slug}': ownership.adminLabel must name one of its text fields, the display name admins may see"
    limits = ownership.get("limits", {})
    if (
        not isinstance(limits, dict)
        or set(limits) - _LIMIT_KEYS
        or any(not isinstance(v, int) or isinstance(v, bool) or not 1 <= v <= _LIMIT_MAX[k] for k, v in limits.items())
    ):
        keys = ", ".join(sorted(_LIMIT_KEYS))
        return f"record type '{slug}': ownership.limits takes whole numbers from 1 up to a ceiling (see the docs) for {keys}"
    has_files = any(isinstance(f, dict) and f.get("type") in FILE_FIELD_TYPES for f in fields)
    files = ownership.get("files")
    if has_files and files is None:
        return f"record type '{slug}' has file fields, so it needs ownership.files saying which file types it accepts and how large"
    if files is not None:
        types = files.get("types") if isinstance(files, dict) else None
        size = files.get("maxSizeMb", DEFAULT_MAX_FILE_MB) if isinstance(files, dict) else None
        if (
            not isinstance(files, dict)
            or set(files) - _FILE_KEYS
            or not isinstance(types, list)
            or not types
            or not all(isinstance(x, str) and _MIME.match(x) for x in types)
            or not isinstance(size, int)
            or isinstance(size, bool)
            or not 1 <= size <= MAX_FILE_MB
        ):
            return f"record type '{slug}': ownership.files takes types (a list like application/pdf or image/*) and maxSizeMb from 1 to {MAX_FILE_MB}"
    for key in ("sharing", "showcase"):
        if ownership.get(key):
            return f"record type '{slug}': ownership.{key} is not supported yet, so a package cannot declare it; leave it out"
    return None


_DISPLAY_TEXT = {"title": 80, "intro": 600, "emptyText": 300, "icon": 16}


def _display_problem(display: object, slug: str) -> str | None:
    """How a site shows this type to the person (tab title, intro, empty text, icon, order): presentation only, all optional."""
    if display is None:
        return None
    if not isinstance(display, dict) or set(display) - set(_DISPLAY_TEXT) - {"order"}:
        return f"record type '{slug}': display takes title, intro, emptyText, icon and order"
    for key, longest in _DISPLAY_TEXT.items():
        value = display.get(key)
        if value is not None and (not isinstance(value, str) or not value.strip() or len(value) > longest):
            return f"record type '{slug}': display.{key} must be text of at most {longest} characters"
    order = display.get("order")
    if order is not None and (not isinstance(order, int) or isinstance(order, bool) or not 0 <= order <= 1000):
        return f"record type '{slug}': display.order must be a whole number from 0 to 1000"
    return None


def route_of(payload: dict, slug: str) -> str:
    return (payload.get("ownership") or {}).get("route", slug)


def create(session, group_id, blueprint, slug: str, name: str, package: str | None) -> str | None:
    """Make the record type. Raises BlueprintParameterError when something stops it (a route another type here already has)."""
    payload = blueprint.payload
    route = route_of(payload, slug)
    if session.query(AppRecordTypes).filter_by(group_id=group_id, route=route).first() is not None:
        from marvin.services.blueprints.apply import BlueprintParameterError

        raise BlueprintParameterError(f"another record type in this workspace already uses the route '{route}'")
    ownership = {k: v for k, v in payload["ownership"].items() if k != "route"}
    if payload.get("display"):
        ownership["display"] = payload["display"]  # how a site shows it; kept beside the rest of what the package declared
    session.add(
        AppRecordTypes(
            session=session,
            group_id=group_id,
            slug=slug,
            name=name,
            route=route,
            schema_json={"fields": payload["schema_json"]["fields"]},
            ownership_json=ownership,
            source_package=package,
        )
    )
    session.flush()
    return None


def update(session, group_id, blueprint, row: AppRecordTypes, package: str | None = None) -> BlueprintApplyResult:
    """Update an installed record type from a newer package: **add fields, add file support, and add file types**. Existing fields, the route,
    the limits and the visibility stay as they are; a request to widen visibility is refused and said so, because it would expose records
    people already saved. A type installed without files is given them when the package asks (its ``ownership.files``, and the per-person
    storage cap if it names one): nothing a person saved is touched, and every file stays private to its owner. A type that already takes
    files can be taught more kinds of file, never fewer, and never a bigger size or a smaller cap, so a package can learn a new picture
    format without everyone's records being rebuilt."""
    result = BlueprintApplyResult(slug=blueprint.slug, kind="record_type", created=False, name=row.name)
    if row.source_package != package:
        result.leave("exists", "a record type with this slug is here and this package did not install it; left as it is")
        return result
    wanted = (blueprint.payload.get("ownership") or {}).get("visibility")
    have_fields = {f.get("key") for f in (row.schema_json or {}).get("fields", [])}
    new_fields = [f for f in blueprint.payload["schema_json"]["fields"] if f.get("key") not in have_fields]
    stored = (row.ownership_json or {}).get("visibility")
    if wanted == "workspace" and stored == "private":
        result.leave("exists", "this package asks for visibility 'workspace', which would expose records people already saved; kept private")
        return result
    display = blueprint.payload.get("display")
    shown = display is not None and display != (row.ownership_json or {}).get("display")
    if shown:  # presentation only, so a newer package may change it; nothing a person saved is touched
        row.ownership_json = {**(row.ownership_json or {}), "display": display}
    opened = _first_files(row, blueprint)
    if opened:  # file support turned on: additive, so no record, field or limit a person has is changed
        row.ownership_json = _with_files(row.ownership_json, blueprint, opened)
    taught = _new_file_types(row, blueprint)
    if taught:  # only ever more kinds of file: what is already taken, and how big, stay as they were
        stored_files = (row.ownership_json or {})["files"]
        row.ownership_json = {**(row.ownership_json or {}), "files": {**stored_files, "types": [*stored_files["types"], *taught]}}
    if not new_fields:
        if shown or taught or opened:
            session.flush()
            result.updated = True
            result.detail = " and ".join(
                ([_opened_detail(opened)] if opened else [])
                + ([f"now takes {', '.join(taught)} files"] if taught else [])
                + (["updated how it is shown"] if shown else [])
            )
            return result
        result.leave("current", "already up to date")
        return result
    if any(f.get("type") in FILE_FIELD_TYPES for f in new_fields) and not (row.ownership_json or {}).get("files"):
        result.leave("exists", "the new fields take files, but this record type was installed without ownership.files; left as it is")
        return result
    row.schema_json = {"fields": [*(row.schema_json or {}).get("fields", []), *new_fields]}
    session.flush()
    result.updated = True
    result.detail = (
        f"added {', '.join(f['key'] for f in new_fields)}"
        + (f" and {_opened_detail(opened)}" if opened else "")
        + (f" and now takes {', '.join(taught)} files" if taught else "")
        + (" and updated how it is shown" if shown else "")
    )
    return result


def _first_files(row: AppRecordTypes, blueprint) -> dict | None:
    """The ``ownership.files`` block the package asks for, when this installed type takes no files yet; None when it already does or the
    package does not ask. (The package's payload was checked on the way in: types, and a size within the ceiling.)"""
    if (row.ownership_json or {}).get("files"):
        return None
    return (blueprint.payload.get("ownership") or {}).get("files") or None


def _with_files(ownership: dict | None, blueprint, files: dict) -> dict:
    """The stored ownership with file support added: the package's files block, and its per-person storage cap when it names one and the
    type has none (a limit is only ever added here, never changed)."""
    out = {**(ownership or {}), "files": {**files, "types": list(dict.fromkeys(files["types"]))}}
    cap = ((blueprint.payload.get("ownership") or {}).get("limits") or {}).get("maxStorageMbPerAccount")
    limits = out.get("limits") or {}
    if cap is not None and "maxStorageMbPerAccount" not in limits:
        out["limits"] = {**limits, "maxStorageMbPerAccount": cap}
    return out


def _opened_detail(files: dict) -> str:
    size = files.get("maxSizeMb", DEFAULT_MAX_FILE_MB)
    return f"now takes files ({', '.join(files['types'])}, up to {size} MB each; every file private to its owner)"


def _new_file_types(row: AppRecordTypes, blueprint) -> list[str]:
    """The file types the package lists that this installed type does not take yet. Nothing when the type was installed without files."""
    stored = ((row.ownership_json or {}).get("files") or {}).get("types")
    if stored is None:
        return []
    wanted = (((blueprint.payload.get("ownership") or {}).get("files")) or {}).get("types") or []
    return [t for t in dict.fromkeys(wanted) if t not in stored]
