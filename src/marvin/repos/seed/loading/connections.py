"""Restores a workspace's connections to other services."""

from typing import Any

from marvin.repos.seed.bundle_columns import import_columns


class ConnectionRestore:
    """Integrations, webhooks in and out, and what listens to events through them."""

    def _import_integrations(self, rows: list[dict[str, Any]]) -> int:
        from marvin.db.models.groups.integrations import IntegrationModel

        return self._import_simple(
            IntegrationModel,
            "slug",
            rows,
            lambda d: (
                d.get("slug"),
                {
                    "provider": d.get("provider"),
                    "name": d.get("name", d.get("slug")),
                    "enabled": d.get("enabled", True),
                    "config": d.get("config"),
                    "secret_ref": d.get("secretRef"),
                    **import_columns(d, "integrations"),
                },
            ),
        )

    def _import_webhooks(self, rows: list[dict[str, Any]]) -> int:
        if not self.repos.group_id or not rows:
            return 0
        from datetime import datetime

        from pydantic import HttpUrl, ValidationError

        from marvin.db.models.groups.webhooks import GroupWebhooksModel, Method
        from marvin.schemas.group.webhook import WebhookCreate
        from marvin.services.event_bus_service.event_types import WebhookMode

        def build(d):
            url = d.get("url")
            if not url:
                return None, None
            try:
                method = Method(d["method"]) if d.get("method") else Method.POST
            except ValueError:
                method = Method.POST
            wt = None
            if d.get("webhookType"):
                try:
                    wt = WebhookMode(d["webhookType"])
                except ValueError:
                    wt = None
            st = None
            if d.get("scheduledTime"):
                try:
                    st = datetime.fromisoformat(d["scheduledTime"])
                except ValueError:
                    st = None
            values = {
                "name": d.get("name"),
                "method": method,
                "webhook_type": wt,
                "enabled": d.get("enabled", False),
                "subscribed_events": d.get("subscribedEvents"),
                "headers_json": d.get("headersJson"),
                "custom_payload": d.get("customPayload"),
                "scheduled_time": st,
                **import_columns(d, "webhooks"),
            }
            try:
                HttpUrl(url)
            except ValidationError as e:  # the column can't read it back: every webhook list would fail on it
                # The message only: the error's own text repeats the address, which can carry a token.
                self.logger.error(f"Webhook {d.get('name')!r} not restored, its URL isn't one: {e.errors()[0]['msg']}")
                self._record("webhooks", d.get("name"), f"not restored, its URL isn't one: {e.errors()[0]['msg']}")
                return None, None
            try:
                WebhookCreate(name=url, url=url)
            except ValidationError as e:
                self._reject(f"webhook {d.get('name')!r}", e)
                values["enabled"] = False
            return url, values

        return self._import_simple(GroupWebhooksModel, "url", rows, build)

    def _import_incoming_webhooks(self, rows: list[dict[str, Any]]) -> int:
        if not self.repos.group_id or not rows:
            return 0
        from marvin.db.models.groups.incoming_webhooks import WorkspaceIncomingWebhookModel

        def build(d):
            slug = d.get("slug")
            if not slug:
                return None, None
            token = d.get("token")
            if token:
                # The token is globally unique — drop it if another webhook already holds it, so
                # the import doesn't fail. Deny-by-default until an admin re-mints one.
                clash = self.repos.session.query(WorkspaceIncomingWebhookModel).filter(WorkspaceIncomingWebhookModel.token == token).first()
                if clash and not (clash.group_id == self.repos.group_id and clash.slug == slug):
                    self.logger.warning(f"Incoming webhook '{slug}': token already in use, importing without it")
                    token = None
            return slug, {
                "name": d.get("name", slug),
                "description": d.get("description"),
                "enabled": d.get("enabled", False),
                "token": token,
                **import_columns(d, "incoming_webhooks"),
            }

        return self._import_simple(WorkspaceIncomingWebhookModel, "slug", rows, build)

    def _import_integration_subscriptions(self, rows: list[dict[str, Any]]) -> int:
        if not self.repos.group_id or not rows:
            return 0
        from marvin.db.models.groups.integration_event_subscriptions import IntegrationEventSubscriptionModel
        from marvin.db.models.groups.integrations import IntegrationModel

        count = 0
        for d in rows:
            try:
                integration = None
                if d.get("integrationSlug"):
                    integration = (
                        self.repos.session.query(IntegrationModel)
                        .filter(IntegrationModel.group_id == self.repos.group_id, IntegrationModel.slug == d["integrationSlug"])
                        .first()
                    )
                if integration is None:
                    self.logger.warning(f"Integration subscription skipped — integration '{d.get('integrationSlug')}' not found")
                    continue

                existing = (
                    self.repos.session.query(IntegrationEventSubscriptionModel)
                    .filter(
                        IntegrationEventSubscriptionModel.group_id == self.repos.group_id,
                        IntegrationEventSubscriptionModel.integration_id == integration.id,
                        IntegrationEventSubscriptionModel.event_type == d.get("eventType"),
                        IntegrationEventSubscriptionModel.action == d.get("action"),
                    )
                    .first()
                )
                if existing:
                    if not self._overwrite:
                        continue
                    existing.args = d.get("args")
                    existing.enabled = d.get("enabled", True)
                    for column, value in import_columns(d, "integration_subscriptions").items():
                        setattr(existing, column, value)
                else:
                    self.repos.session.add(
                        IntegrationEventSubscriptionModel(
                            session=self.repos.session,
                            group_id=self.repos.group_id,
                            integration_id=integration.id,
                            event_type=d.get("eventType"),
                            action=d.get("action"),
                            args=d.get("args"),
                            enabled=d.get("enabled", True),
                            **import_columns(d, "integration_subscriptions"),
                        )
                    )
                self.repos.session.commit()
                count += 1
            except Exception as e:
                self.repos.session.rollback()
                self.logger.error(f"Failed to import integration subscription: {e}")
                self._record("integration_subscriptions", d.get("integrationSlug"), e)
        return count
