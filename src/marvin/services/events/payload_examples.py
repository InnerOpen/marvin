"""
The example webhook payload an event type shows on the Events page: what a subscription receives.

The shape comes from the catalog entry: its `example` when someone wrote one, else a dummy built from its `payload`
model (every required field, plus the optional ones the entry offers as variables), else the generic stub for an
event that carries no data of its own. The envelope is the same for all of them.
"""

import types
import typing
from datetime import date, datetime
from enum import Enum
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID

from pydantic import BaseModel

if TYPE_CHECKING:
    from marvin.services.events.event_catalog import CatalogEntry

_EXAMPLE_TIMESTAMP = "2026-07-16T00:34:37Z"
_WORKSPACE_ID = "<workspace-uuid>"

_OPERATION_BY_SUFFIX = (
    (("_created", "_added", "_attached", "_uploaded", "_applied", "_granted"), "create"),
    (("_deleted", "_removed", "_detached"), "delete"),
    (
        ("_updated", "_changed", "_trashed", "_restored", "_archived", "_published", "_unpublished", "_enabled", "_disabled", "_rotated", "_revoked"),
        "update",
    ),
)


def payload_example(event_type: str, entry: "CatalogEntry | None") -> dict:
    """The example webhook payload for an event type: the envelope a subscription receives around `documentData`."""
    return {
        "eventType": event_type,
        "eventId": "851a54f3-bc85-4123-aa35-7c139db2cb59",
        "timestamp": _EXAMPLE_TIMESTAMP,
        "workspaceId": _WORKSPACE_ID,
        "integrationId": "marvin_integration",
        "message": {"title": event_type.replace("_", " ").title(), "body": f"Event: {event_type}"},
        "documentData": document_data_example(event_type, entry),
    }


def document_data_example(event_type: str, entry: "CatalogEntry | None") -> dict:
    if entry is not None and entry.example is not None:
        return entry.example
    if entry is not None and entry.payload is not None:
        return derived_example(event_type, entry)
    return {"documentType": "generic", "operation": "info", "workspaceId": _WORKSPACE_ID}


def derived_example(event_type: str, entry: "CatalogEntry") -> dict:
    """A dummy of the entry's payload model, keyed as it goes over the wire (camelCase). The fields are the required
    ones and the optional ones the entry offers as variables, whose catalog example stands in for the value."""
    model = entry.payload
    offered = {v.slug: v.example for v in entry.variables}
    data: dict[str, Any] = {}
    for name, field in model.model_fields.items():
        if name == "operation":
            value = _operation(event_type, field)
        elif name != "document_type" and not field.is_required() and name not in offered:
            continue
        else:
            value = _dummy(field.annotation, name, offered.get(name), field.default if not field.is_required() else None)
        data[field.alias or name] = value
    return data


def _operation(event_type: str, field) -> str:
    if not field.is_required():
        return field.default.value
    for suffixes, operation in _OPERATION_BY_SUFFIX:
        if event_type.endswith(suffixes):
            return operation
    return "info"


def _placeholder(name: str) -> str:
    if "email" in name:
        return "user@example.com"
    if name.endswith("_url"):
        return "https://example.com"
    return f"<{name.replace('_', '-')}>"


def _dummy(annotation: Any, name: str, offered: str | None, default: Any = None) -> Any:
    """A value of the annotated type: the field's own default for an enum, else the catalog's example for a string field,
    else a placeholder of that type."""
    if isinstance(default, Enum):
        return default.value
    origin = typing.get_origin(annotation)
    if origin in (typing.Union, types.UnionType):
        arms = [a for a in typing.get_args(annotation) if a is not type(None)]
        return _dummy(arms[0], name, offered)
    if origin is Literal:
        return typing.get_args(annotation)[0]
    if origin in (list, set, frozenset, tuple):
        return []
    if origin is dict or annotation is dict:
        return {}
    if annotation is bool:
        return True
    if annotation is int:
        return 1
    if annotation is float:
        return 1.0
    if annotation is str:
        return offered if offered is not None else _placeholder(name)
    if annotation is UUID or getattr(annotation, "__name__", "") == "UUID4":
        return _WORKSPACE_ID if name == "workspace_id" else f"<{name.removesuffix('_id').replace('_', '-')}-uuid>"
    if isinstance(annotation, type):
        if issubclass(annotation, datetime):
            return _EXAMPLE_TIMESTAMP
        if issubclass(annotation, date):
            return "2026-07-16"
        if issubclass(annotation, Enum):
            return next(iter(annotation)).value
        if issubclass(annotation, BaseModel):
            return {f.alias or n: _dummy(f.annotation, n, None) for n, f in annotation.model_fields.items() if f.is_required()}
    return _placeholder(name)
