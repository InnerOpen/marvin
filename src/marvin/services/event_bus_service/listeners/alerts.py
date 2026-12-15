"""Sends alerts and to-dos past the bell: platform alerts, workspace notifications and web push."""

from typing import Any, cast

from pydantic import UUID4

from marvin.services.event_bus_service.event_types import Event

from .base import EventListenerBase


class PlatformAlertListener(EventListenerBase):
    """Sends platform events past the bell — email, chat — as Admin → Platform alerts says
    (services/platform_alerts.py). Once per dispatched event, whatever workspace it's stored under; any
    event type that can't alert costs one set lookup."""

    def __init__(self, group_id: UUID4) -> None:
        super().__init__(group_id, cast(Any, None))  # sends directly; no publisher

    def get_subscribers(self, event: Event) -> list[str]:
        from marvin.services import platform_alerts

        if event.event_type.name not in platform_alerts.ALERT_EVENT_TYPES:
            return []
        with self.ensure_session() as session:
            settings = platform_alerts.load(session)
        return ["platform_alerts"] if settings.enabled_kind(event.event_type.name, platform_alerts.event_data(event)) else []

    def publish_to_subscribers(self, event: Event, subscribers: list[str]) -> None:
        from marvin.services import platform_alerts

        with self.ensure_session() as session:
            platform_alerts.deliver(session, event)


class WorkspaceAlertListener(EventListenerBase):
    """Sends the workspace's own failures past the bell — email, chat — as Settings → Automation →
    Notifications says (services/workspace_alerts.py): once per incident, and a note when it works again.
    Never a platform event or one without a workspace; any other event type costs one set lookup."""

    def __init__(self, group_id: UUID4) -> None:
        super().__init__(group_id, cast(Any, None))  # sends directly; no publisher

    def get_subscribers(self, event: Event) -> list[str]:
        from marvin.services import workspace_alerts

        return ["workspace_notifications"] if workspace_alerts.wants(self.group_id, event) else []

    def publish_to_subscribers(self, event: Event, subscribers: list[str]) -> None:
        from marvin.services import workspace_alerts

        with self.ensure_session() as session:
            workspace_alerts.deliver(session, self.group_id, event)


class PushNotificationListener(EventListenerBase):
    """Pushes what the bell asks a person to act on — an AI approval, a form submission, a scheduled publish
    that's waiting — to the devices of the people it's for (services/push_notifications.py). Inert unless Web
    Push is configured; any other event type costs one set lookup."""

    def __init__(self, group_id: UUID4) -> None:
        super().__init__(group_id, cast(Any, None))  # sends directly; no publisher

    def get_subscribers(self, event: Event) -> list[str]:
        from marvin.services import push_notifications

        return ["web_push"] if push_notifications.wants(self.group_id, event) else []

    def publish_to_subscribers(self, event: Event, subscribers: list[str]) -> None:
        from marvin.services import push_notifications

        with self.ensure_session() as session:
            push_notifications.deliver(session, self.group_id, event)
