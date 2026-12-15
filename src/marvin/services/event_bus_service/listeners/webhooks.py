"""Delivers events to a workspace's webhooks, scheduled ones included."""

from datetime import UTC, datetime, timedelta
from typing import cast

from fastapi.encoders import jsonable_encoder
from pydantic import UUID4
from sqlalchemy import or_, select

from marvin.db.models.groups.webhooks import GroupWebhooksModel
from marvin.schemas.group.webhook import WebhookRead
from marvin.services.event_bus_service.event_types import Event, EventOperation, EventTypes, EventWebhookData, WebhookMode
from marvin.services.event_bus_service.publisher import WebhookPublisher
from marvin.services.webhooks.stats import SCHEDULED_STATS

from .base import EventListenerBase, _platform_event


def _resolve_webhook_headers(webhook_config: "WebhookRead", group_id) -> dict[str, str] | None:
    """Resolve {{SLUG}} references in webhook headers using the configured secret backend."""
    raw = getattr(webhook_config, "headers", None) or getattr(webhook_config, "headers_json", None)
    if not raw:
        return None
    from marvin.services.secrets.resolver import resolve_dict

    return resolve_dict(raw, group_id)


def _daily_run_in(first: datetime, start: datetime, end: datetime) -> bool:
    """Whether a run that repeats daily from `first` falls in [start, end)."""
    first = first if first.tzinfo else first.replace(tzinfo=UTC)
    days = max(0, -((first - start) // timedelta(days=1)))  # whole days from `first` to the first run not before `start`
    return first + timedelta(days=days) < end


class WebhookEventListener(EventListenerBase):
    """
    Event listener that handles events by triggering configured group webhooks.

    It specifically listens for `EventTypes.webhook_task` events, which are expected
    to carry `EventWebhookData` detailing a time range. It then finds scheduled
    webhooks within that time range for the group and publishes event data to them.
    It can also invoke registered functions based on `webhook.webhook_type` to generate
    dynamic data for the webhook payload.
    """

    def __init__(self, group_id: UUID4) -> None:
        """
        Initializes the WebhookEventListener for a specific group.

        Args:
            group_id (UUID4): The ID of the group whose webhooks will be processed.
        """
        super().__init__(group_id, WebhookPublisher())  # Uses WebhookPublisher for dispatching

    def get_subscribers(self, event: Event) -> list[WebhookRead]:
        """
        Retrieves a list of webhooks that should receive this event.

        This method handles two types of webhook triggers:
        1. Scheduled webhooks (`EventTypes.webhook_task`) - time-based triggers
        2. Event-subscribed webhooks - webhooks that subscribe to specific event types

        Args:
            event (Event): The event to find subscribers for.

        Returns:
            list[WebhookRead]: A list of `WebhookRead` schemas for webhooks that
                               should be triggered by this event.
        """
        if event.event_type == EventTypes.webhook_task and isinstance(event.document_data, EventWebhookData):
            webhook_event_data: EventWebhookData = cast(EventWebhookData, event.document_data)
            scheduled = self.get_scheduled_webhooks(webhook_event_data.webhook_start_dt, webhook_event_data.webhook_end_dt)
            self.logger.debug(f"webhook_task: {len(scheduled)} scheduled webhook(s) in window")
            return scheduled

        if _platform_event(event):
            return []

        # Event-driven: find webhooks subscribed to this event type
        from marvin.db.models.groups.webhook_event_subscriptions import WebhookEventSubscriptionModel

        with self.ensure_session() as session:
            filtered = (
                session.execute(
                    select(GroupWebhooksModel)
                    .join(WebhookEventSubscriptionModel, WebhookEventSubscriptionModel.webhook_id == GroupWebhooksModel.id)
                    .where(
                        GroupWebhooksModel.enabled == True,  # noqa: E712
                        GroupWebhooksModel.group_id == self.group_id,
                        GroupWebhooksModel.webhook_type == WebhookMode.event_driven,
                        WebhookEventSubscriptionModel.event_type == event.event_type.name,
                    )
                )
                .scalars()
                .all()
            )

            if filtered:
                self.logger.info(
                    f"event:{event.event_type.name} → {len(filtered)} webhook(s): " + ", ".join(wh.name or str(wh.id) for wh in filtered)
                )
            else:
                self.logger.debug(f"event:{event.event_type.name} → no webhook subscribers")

            return [WebhookRead.model_validate(wh) for wh in filtered]

    def publish_to_subscribers(self, event: Event, subscribers_webhooks: list[WebhookRead]) -> None:
        """Publish event data to each webhook subscriber."""
        from marvin.services.webhooks.substitution import apply_substitutions

        if event.event_type != EventTypes.webhook_task:
            # Event-driven path
            for webhook_config in subscribers_webhooks:
                self.logger.debug(f"  → firing event-driven webhook '{webhook_config.name}' [{webhook_config.method.name} {webhook_config.url}]")
                resolved_headers = _resolve_webhook_headers(webhook_config, self.group_id)
                payload_override = None
                if webhook_config.custom_payload:
                    ws_name, ws_slug = "", ""
                    try:
                        with self.ensure_repos(self.group_id) as repos:
                            grp = repos.groups.get_one(self.group_id)
                            if grp:
                                ws_name = getattr(grp, "name", "") or ""
                                ws_slug = getattr(grp, "slug", "") or ""
                    except Exception:
                        pass
                    ctx = {
                        "trigger": event.event_type.name,
                        "timestamp": event.timestamp.isoformat() if event.timestamp else "",
                        "workspace_name": ws_name,
                        "workspace_slug": ws_slug,
                    }
                    base = jsonable_encoder(event, exclude_none=True)
                    base["meta"] = apply_substitutions(webhook_config.custom_payload, self.group_id, ctx)
                    payload_override = base
                self.publisher.publish(
                    event,
                    [webhook_config.url],
                    method=webhook_config.method.name,
                    webhook_id=webhook_config.id,
                    group_id=self.group_id,
                    headers=resolved_headers,
                    payload_override=payload_override,
                    webhook_name=webhook_config.name,
                )
            return

        # Scheduled webhook_task path
        if not isinstance(event.document_data, EventWebhookData):
            self.logger.warning(f"WebhookEventListener: unexpected document_data type: {type(event.document_data)}")
            return

        webhook_event_data: EventWebhookData = cast(EventWebhookData, event.document_data)
        now_iso = datetime.now(UTC).isoformat()

        # Build substitution context once — used by all webhooks in this batch
        workspace_name = ""
        workspace_slug = ""
        try:
            with self.ensure_repos(self.group_id) as repos:
                group = repos.groups.get_one(self.group_id)
                if group:
                    workspace_name = getattr(group, "name", "") or ""
                    workspace_slug = getattr(group, "slug", "") or ""
        except Exception:
            pass

        context = {
            "timestamp": now_iso,
            "workspace_name": workspace_name,
            "workspace_slug": workspace_slug,
            "trigger": "scheduled",
        }

        for webhook_config in subscribers_webhooks:
            self.logger.debug(
                f"  → scheduled webhook '{webhook_config.name}' "
                f"[{webhook_config.method.name if webhook_config.method else 'POST'} {webhook_config.url}] "
                f"type={webhook_config.webhook_type.value if webhook_config.webhook_type else 'generic'}"
            )

            handler_data: dict = {}
            webhook_type_name = webhook_config.webhook_type.value if webhook_config.webhook_type else "generic"

            if webhook_event_data.operation == EventOperation.info:
                if stats := SCHEDULED_STATS.get(webhook_type_name):
                    with self.ensure_session() as session:
                        try:
                            handler_data = stats(session, webhook_config, self.group_id)
                        except Exception as e:
                            self.logger.error(f"Error reading stats for webhook {webhook_config.name} (type={webhook_type_name}): {e}")

            # Mirror event-driven shape: context at top level, stats in data
            clean_payload: dict = {
                "timestamp": now_iso,
                "workspaceId": str(self.group_id),
                "workspaceName": workspace_name,
                "workspaceSlug": workspace_slug,
                "webhookType": webhook_type_name,
            }
            if handler_data:
                clean_payload["documentData"] = handler_data
            if webhook_config.custom_payload:
                clean_payload["meta"] = apply_substitutions(webhook_config.custom_payload, self.group_id, context)

            self.logger.info(
                f"WEBHOOK FIRING: '{webhook_config.name}' "
                f"[{webhook_config.method.name if webhook_config.method else 'POST'} {webhook_config.url}] "
                f"type={webhook_type_name}"
            )
            resolved_headers = _resolve_webhook_headers(webhook_config, self.group_id)
            self.publisher.publish(
                event,
                [webhook_config.url],
                method=webhook_config.method.name,
                webhook_id=webhook_config.id,
                group_id=self.group_id,
                headers=resolved_headers,
                payload_override=clean_payload,
                webhook_name=webhook_config.name,
            )

    def get_scheduled_webhooks(self, start_datetime: datetime, end_datetime: datetime) -> list[WebhookRead]:  # Renamed params
        """
        The enabled scheduled webhooks of the listener's group with a daily run in the window
        (inclusive of start, exclusive of end).

        `scheduled_time` is the first run: the webhook fires then and at the same time of day (UTC) on every
        day after. Event-driven and workflow webhooks have no schedule, whatever time their row still holds.

        Args:
            start_datetime (datetime): The start of the datetime window (inclusive).
            end_datetime (datetime): The end of the datetime window (exclusive).

        Returns:
            list[WebhookRead]: A list of `WebhookRead` schemas for matching scheduled webhooks.
        """
        start, end = start_datetime.astimezone(UTC), end_datetime.astimezone(UTC)
        with self.ensure_session() as session:
            stmt = select(GroupWebhooksModel).where(
                GroupWebhooksModel.enabled == True,  # noqa: E712 - SQLAlchemy specific comparison
                or_(
                    GroupWebhooksModel.webhook_type.is_(None),
                    GroupWebhooksModel.webhook_type.notin_((WebhookMode.event_driven, WebhookMode.workflow)),
                ),
                GroupWebhooksModel.scheduled_time < end,  # its first run has come
                GroupWebhooksModel.group_id == self.group_id,  # Scope to listener's group
            )
            db_webhooks = session.execute(stmt).scalars().all()
            # Today's occurrence is worked out here: date arithmetic in SQL differs between SQLite and Postgres.
            return [WebhookRead.model_validate(w) for w in db_webhooks if _daily_run_in(w.scheduled_time, start, end)]
