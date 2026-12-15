"""The entry events an AI write raises when it goes through the repository, not the entry service: compose, revise and
write-back. Without them the entry misses its reactions (re-embedding, smart collections, the RAG index)."""

from marvin.core.root_logger import get_logger
from marvin.db.models.groups.groups import Groups
from marvin.services.event_bus_service.event_types import EventEntryData, EventOperation, EventTypes

logger = get_logger(__name__)


def emit_entry_event(bus, session, entry, *, group_id, user_id, message: str, created: bool = False, type_slug: str | None = None) -> None:
    """Dispatch `entry_created` (from `entry_management`) or `entry_updated` (from `ai_operations`). Best-effort."""
    event_type = EventTypes.entry_created if created else EventTypes.entry_updated
    try:
        group = session.get(Groups, group_id)
        bus.dispatch(
            integration_id="entry_management" if created else "ai_operations",
            group_id=group_id,
            event_type=event_type,
            document_data=EventEntryData(
                operation=EventOperation.create if created else EventOperation.update,
                entry_id=entry.id,
                entry_title=entry.title,
                entry_type=type_slug,
                workspace_id=group_id,
                workspace_name=getattr(group, "name", None),
                author_id=user_id,
            ),
            message=message,
            user_id=user_id,
            entity_id=entry.id,
            entity_type="entry",
        )
    except Exception as e:  # noqa: BLE001 — the entry is written; a lost event must not fail the request
        logger.error(f"Failed to dispatch {event_type.name} for entry {entry.id}: {e}", exc_info=True)
