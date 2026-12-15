"""The event bus's listeners, and which of them are built-in reactions.

Each listener lives in ``listeners/``, one module per subject: the shared base (``base``), the audit and console logs
(``logs``), webhooks, integrations, emails, alerts, workflows (``automations``), scheduled tasks, and the content
reactions (indexing, media embeds, site rebuild, smart collections). The classes are importable from here, and
``EventBusService._get_listeners`` decides the order they run in.
"""

from marvin.services.event_bus_service.listeners.alerts import (  # noqa: F401 — re-exported
    PlatformAlertListener,
    PushNotificationListener,
    WorkspaceAlertListener,
)
from marvin.services.event_bus_service.listeners.automations import AutomationReactionListener  # noqa: F401 — re-exported
from marvin.services.event_bus_service.listeners.base import BuiltinReaction, EventListenerBase, _platform_event  # noqa: F401 — re-exported
from marvin.services.event_bus_service.listeners.emails import EmailEventListener  # noqa: F401 — re-exported
from marvin.services.event_bus_service.listeners.indexing import IndexingReactionListener
from marvin.services.event_bus_service.listeners.integrations import IntegrationEventListener  # noqa: F401 — re-exported
from marvin.services.event_bus_service.listeners.logs import AuditLogListener, ConsoleEventListener  # noqa: F401 — re-exported
from marvin.services.event_bus_service.listeners.media_embeds import MediaEmbedReactionListener
from marvin.services.event_bus_service.listeners.scheduled_tasks import (
    REPEATED_FAILURE_WINDOW,  # noqa: F401 — re-exported
    ScheduledTaskListener,
)
from marvin.services.event_bus_service.listeners.site_rebuild import SiteRebuildReactionListener
from marvin.services.event_bus_service.listeners.smart_collections import SmartCollectionReactionListener
from marvin.services.event_bus_service.listeners.webhooks import (  # noqa: F401 — re-exported
    WebhookEventListener,
    _daily_run_in,
    _resolve_webhook_headers,
)

from .event_types import EventTypes

BUILTIN_REACTIONS: tuple[type[BuiltinReaction], ...] = (
    ScheduledTaskListener,
    IndexingReactionListener,
    MediaEmbedReactionListener,
    SiteRebuildReactionListener,
    SmartCollectionReactionListener,
)
"""Every built-in reaction, in the order EventBusService runs them."""


def builtin_reactions(event_type: EventTypes | str) -> list[tuple[str, type[BuiltinReaction]]]:
    """The built-in reactions to an event type (a member or its name), as (label, listener class) pairs."""
    name = getattr(event_type, "name", event_type)
    return [(cls.label, cls) for cls in BUILTIN_REACTIONS if name in {e.name for e in cls.reacts_to()}]
