"""Listeners that write an event down: the audit log (first on the bus) and the console."""

from pydantic import UUID4

from marvin.services.event_bus_service.event_types import Event

from .base import EventListenerBase


class ConsoleEventListener(EventListenerBase):
    """
    Event listener that logs all events to the console for debugging.

    This listener is useful during development to see events in real-time
    without needing to configure external webhooks or notification services.
    """

    def __init__(self, group_id: UUID4) -> None:
        """
        Initializes the ConsoleEventListener for a specific group.

        Args:
            group_id (UUID4): The ID of the group this listener is associated with.
        """
        from ..publisher import ConsolePublisher

        super().__init__(group_id, ConsolePublisher())

    def get_subscribers(self, event: Event) -> list[str]:
        """
        Returns a list of subscribers for console logging.

        For ConsoleEventListener, we always return ["console"] to indicate
        that all events should be logged to the console.

        Args:
            event (Event): The event to log.

        Returns:
            list[str]: Always returns ["console"] to log all events.
        """
        from marvin.services.events.event_catalog import INTERNAL_EVENT_TYPES

        if event.event_type.name in INTERNAL_EVENT_TYPES:  # scheduler plumbing stays out of the console
            return []
        return ["console"]

    def publish_to_subscribers(self, event: Event, subscribers: list[str]) -> None:
        """
        Publishes the event to the console logger.

        Args:
            event (Event): The event to log.
            subscribers (list[str]): List of subscribers (ignored, always logs to console).
        """
        # Use the ConsolePublisher to log the event
        self.publisher.publish(event, subscribers)


class AuditLogListener(EventListenerBase):
    """
    Event listener that persists all events to the database for audit trail.

    This listener creates an immutable record of every event that occurs in Marvin,
    enabling event history queries, entity timelines, and user activity tracking.
    It should be registered first in the listener chain to ensure events are
    persisted even if subsequent listeners fail.
    """

    def __init__(self, group_id: UUID4) -> None:
        """
        Initializes the AuditLogListener for a specific group.

        Args:
            group_id (UUID4): The ID of the group this listener is associated with.
        """
        from ..publisher import AuditLogPublisher

        super().__init__(group_id, AuditLogPublisher())

    def get_subscribers(self, event: Event) -> list[str]:
        """
        Returns a list of subscribers for audit logging.

        Args:
            event (Event): The event to persist.

        Returns:
            list[str]: ["database"] to persist the event, or [] when this workspace doesn't audit its type.
        """
        # The catalog declares each type's default (`audited`); a workspace admin may override it per type
        # (services/events/audit_settings.py). Locked (security) types and types without a catalog entry are
        # always audited, and so is everything if the workspace's setting can't be read.
        from marvin.services.events.audit_settings import is_audited

        if not is_audited(self.group_id, event.event_type.name):
            return []
        if any(is_audited(self.group_id, name) for name in event.covered_by):
            return []  # already in the log under that type
        return ["database"]

    def publish_to_subscribers(self, event: Event, subscribers: list[str]) -> None:
        """
        Publishes the event to the audit log database.

        Args:
            event (Event): The event to persist.
            subscribers (list[str]): List of subscribers (ignored, always persists to database).
        """
        # Use the AuditLogPublisher to persist the event
        self.publisher.publish(event, subscribers)
