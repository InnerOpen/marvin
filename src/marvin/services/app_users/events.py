"""The events a site's people cause (Event types ``app_*``): one place that builds and sends them.

Ids, kinds and sizes only. The Event Log is open to every member of the workspace and an event reaches webhooks, integrations and email
subscriptions, so no email, name, password or anything inside a record or file is ever put in one.
"""

from __future__ import annotations

from marvin.core.acting import without_account
from marvin.services.event_bus_service.event_types import (
    EventAppAccountData,
    EventAppFileData,
    EventAppRecordData,
    EventAppUsageData,
    EventOperation,
    EventTypes,
)

SOURCE = "app_users"


def _send(bus, group, event_type, data, *, entity_type: str, entity_id=None, message: str = "", user_id=None, account_gone: bool = False) -> None:
    """Send it, never failing the request that caused it. `account_gone`: the account is deleted, so the event is not logged against it."""
    if bus is None:
        return
    try:
        if account_gone:
            with without_account():
                bus.dispatch(SOURCE, group.id, event_type, data, message=message, user_id=user_id, entity_id=entity_id, entity_type=entity_type)
        else:
            bus.dispatch(SOURCE, group.id, event_type, data, message=message, user_id=user_id, entity_id=entity_id, entity_type=entity_type)
    except Exception:  # noqa: BLE001 - an event must never break a sign-up or a save
        import logging

        logging.getLogger(__name__).exception("could not send %s", event_type)


def signed_up(bus, group, account_id) -> None:
    data = EventAppAccountData(operation=EventOperation.create, account_id=account_id, status="active", workspace_name=group.name)
    _send(
        bus, group, EventTypes.app_account_signed_up, data, entity_type="app_account", entity_id=account_id, message="A person signed up on the site"
    )


def locked(bus, group, account_id) -> None:
    data = EventAppAccountData(account_id=account_id, workspace_name=group.name)
    _send(bus, group, EventTypes.app_account_locked, data, entity_type="app_account", entity_id=account_id, message="A site account was locked")


def status_changed(bus, group, account_id, status: str, previous: str | None, admin_user_id=None) -> None:
    data = EventAppAccountData(
        operation=EventOperation.update, account_id=account_id, status=status, previous_status=previous, workspace_name=group.name
    )
    _send(
        bus, group, EventTypes.app_account_status_changed, data, entity_type="app_account", entity_id=account_id, user_id=admin_user_id,
        message=f"A site account was {'disabled' if status == 'disabled' else 'enabled'}",
    )  # fmt: skip


def deleted(bus, group, account_id, records_removed: int | None = None, admin_user_id=None) -> None:
    data = EventAppAccountData(operation=EventOperation.delete, account_id=None, records_removed=records_removed, workspace_name=group.name)
    _send(
        bus, group, EventTypes.app_account_deleted, data, entity_type="app_account", entity_id=account_id, user_id=admin_user_id,
        message="A site account was deleted", account_gone=True,
    )  # fmt: skip


def promoted(bus, group, user_id, role: str, admin_user_id=None) -> None:
    data = EventAppAccountData(operation=EventOperation.update, user_id=user_id, role=role, workspace_name=group.name)
    _send(
        bus, group, EventTypes.app_account_promoted, data, entity_type="member", entity_id=user_id, user_id=admin_user_id,
        message="A site account was made a workspace member", account_gone=True,
    )  # fmt: skip


def demoted(bus, group, account_id, admin_user_id=None) -> None:
    data = EventAppAccountData(operation=EventOperation.update, account_id=account_id, workspace_name=group.name)
    _send(
        bus, group, EventTypes.app_account_demoted, data, entity_type="app_account", entity_id=account_id, user_id=admin_user_id,
        message="A workspace member was made a site account",
    )  # fmt: skip


def record_saved(bus, group, record, type_slug: str, *, created: bool, file_count: int = 0) -> None:
    data = EventAppRecordData(
        operation=EventOperation.create if created else EventOperation.update,
        record_id=record.id,
        record_type=type_slug,
        account_id=record.owner_account_id,
        user_id=record.owner_user_id,
        size_bytes=record.size_bytes or 0,
        file_count=file_count,
        workspace_name=group.name,
    )
    _send(
        bus, group, EventTypes.app_record_saved, data, entity_type="app_record", entity_id=record.id, user_id=record.owner_user_id,
        message="A record was saved on the site",
    )  # fmt: skip


def record_deleted(bus, group, record, type_slug: str) -> None:
    data = EventAppRecordData(
        operation=EventOperation.delete,
        record_id=record.id,
        record_type=type_slug,
        account_id=record.owner_account_id,
        user_id=record.owner_user_id,
        size_bytes=record.size_bytes or 0,
        workspace_name=group.name,
    )
    _send(
        bus, group, EventTypes.app_record_deleted, data, entity_type="app_record", entity_id=record.id, user_id=record.owner_user_id,
        message="A record was deleted on the site",
    )  # fmt: skip


def file_uploaded(bus, group, file_row) -> None:
    data = EventAppFileData(
        file_id=file_row.id,
        account_id=file_row.owner_account_id,
        user_id=file_row.owner_user_id,
        content_type=file_row.content_type,
        size_bytes=file_row.size_bytes,
        workspace_name=group.name,
    )
    _send(
        bus, group, EventTypes.app_file_uploaded, data, entity_type="app_file", entity_id=file_row.id, user_id=file_row.owner_user_id,
        message="A file was uploaded on the site",
    )  # fmt: skip


def cap_reached(bus_or_none, group, account_id, cap_usd: float, spent_usd: float) -> None:
    data = EventAppUsageData(account_id=account_id, cap_usd=cap_usd, spent_usd=spent_usd, workspace_name=group.name)
    _send(
        bus_or_none, group, EventTypes.app_usage_cap_reached, data, entity_type="app_account", entity_id=account_id,
        message="A site person reached their monthly AI cap",
    )  # fmt: skip
