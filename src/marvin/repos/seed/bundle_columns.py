"""The model columns a workspace bundle carries, shared by the exporter and the loader so the two cannot drift.

Each travels under its camelCase name (``is_public`` → ``isPublic``). The loader takes only the keys a bundle
holds, so a bundle written before a column was carried leaves that column as it is.
tests/test_workspace_bundle_roundtrip.py fails on a column that is neither carried nor listed as left behind.
"""

from datetime import datetime
from enum import Enum
from typing import Any

from humps.main import camelize

from marvin.services.blueprints.packages import COLLECTION_COLUMNS, ENTRY_TYPE_COLUMNS

_PROVENANCE = ("source_blueprint", "source_package")

#: section -> the columns carried beyond the keys the exporter and loader name themselves
COLUMNS: dict[str, tuple[str, ...]] = {
    "collections": (*COLLECTION_COLUMNS, *_PROVENANCE),
    "entry_types": ENTRY_TYPE_COLUMNS,
    "assets": ("scope", "trashed_at", "origin", "orientation"),
    "resources": ("trashed_at",),
    "site": (
        "private_group",
        "first_day_of_week",
        "integration_alert_reminder_hours",
        "workflow_max_steps",
        "approval_expires_hours",
        "paid_approvals_per_day",
        "trash_auto_empty_days",
        "email_branding_json",
        "submission_protection_json",
        "audit_overrides_json",
        "custom_events_json",
    ),
    "integrations": ("error_overrides",),
    "webhooks": ("source_blueprint",),
    "agents": ("playbooks", "check_work"),
    "incoming_webhooks": (
        "signing_secret_ref",
        "signature_header",
        "signature_scheme",
        "signature_url",
        "signature_config",
        "verification_scheme",
        "verification_config",
        "verify_token_ref",
        *_PROVENANCE,
    ),
    "automations": ("agent_draft", "source_recipe", "source_recipe_version", "source_definition_hash", *_PROVENANCE),
    "scheduled_tasks": _PROVENANCE,
    "integration_subscriptions": ("source_blueprint",),
}

_DATETIMES = frozenset({"trashed_at"})


def parse_datetime(value: Any) -> datetime | None:
    """A bundle's ISO string as a datetime (SQLite takes nothing else), or None."""
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) and value else value or None


def export_columns(row: Any, section: str) -> dict[str, Any]:
    out = {}
    for column in COLUMNS[section]:
        value = getattr(row, column)
        if isinstance(value, datetime):
            value = value.isoformat()
        elif isinstance(value, Enum):
            value = value.value
        out[camelize(column)] = value
    return out


def import_columns(data: dict[str, Any], section: str) -> dict[str, Any]:
    values = {column: data[camelize(column)] for column in COLUMNS[section] if camelize(column) in data}
    return {column: parse_datetime(value) if column in _DATETIMES else value for column, value in values.items()}
