"""Exports a workspace's connections to other services."""

from typing import Any

from marvin.repos.seed.bundle_columns import export_columns


class ConnectionExport:
    """Integrations, webhooks in and out, and what listens to events through them."""

    def _export_integrations(self) -> list[dict[str, Any]]:
        """External service connections. Credential is not on the row — only secret_ref (see secrets)."""
        from marvin.db.models.groups.integrations import IntegrationModel

        return [
            {
                "provider": r.provider,
                "name": r.name,
                "slug": r.slug,
                "enabled": r.enabled,
                "config": r.config,
                "secretRef": r.secret_ref,
                **export_columns(r, "integrations"),
            }
            for r in self._group_rows(IntegrationModel)
        ]

    def _export_webhooks(self) -> list[dict[str, Any]]:
        """Outgoing webhooks. {{SLUG}} references in headers resolve to secrets at send time."""
        from marvin.db.models.groups.webhooks import GroupWebhooksModel

        return [
            {
                "name": r.name,
                "url": str(r.url) if r.url is not None else None,
                # method/webhook_type are Python enums — export the plain value (json-serializable).
                "method": getattr(r.method, "value", r.method),
                "webhookType": getattr(r.webhook_type, "value", r.webhook_type),
                "enabled": r.enabled,
                "subscribedEvents": r.subscribed_events,
                "headersJson": r.headers_json,
                "customPayload": r.custom_payload,
                "scheduledTime": r.scheduled_time.isoformat() if r.scheduled_time else None,
                **export_columns(r, "webhooks"),
            }
            for r in self._group_rows(GroupWebhooksModel, order_col="name")
        ]

    def _export_incoming_webhooks(self) -> list[dict[str, Any]]:
        """Inbound webhook endpoints. The token is carried so restored URLs keep working."""
        from marvin.db.models.groups.incoming_webhooks import WorkspaceIncomingWebhookModel

        return [
            {
                "name": r.name,
                "slug": r.slug,
                "description": r.description,
                "enabled": r.enabled,
                "token": r.token,
                **export_columns(r, "incoming_webhooks"),
            }
            for r in self._group_rows(WorkspaceIncomingWebhookModel)
        ]

    def _export_integration_subscriptions(self) -> list[dict[str, Any]]:
        """Integration event subscriptions. The integration FK is exported as its slug."""
        from marvin.db.models.groups.integration_event_subscriptions import IntegrationEventSubscriptionModel
        from marvin.db.models.groups.integrations import IntegrationModel

        out = []
        for r in self._group_rows(IntegrationEventSubscriptionModel, order_col="event_type"):
            integration = self.repos.session.query(IntegrationModel).filter(IntegrationModel.id == r.integration_id).first()
            out.append(
                {
                    "integrationSlug": integration.slug if integration else None,
                    "eventType": r.event_type,
                    "action": r.action,
                    "args": r.args,
                    "enabled": r.enabled,
                    **export_columns(r, "integration_subscriptions"),
                }
            )
        return out
