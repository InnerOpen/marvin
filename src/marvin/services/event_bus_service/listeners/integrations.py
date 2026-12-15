"""Runs the integration actions wired to events."""

from typing import Any, cast

from fastapi.encoders import jsonable_encoder
from pydantic import UUID4

from marvin.services.event_bus_service.event_types import Event, EventTypes

from .base import EventListenerBase, _platform_event


class IntegrationEventListener(EventListenerBase):
    """Runs integration actions wired to events (the integration_event_subscriptions table).

    This is how integrations are *consumed*: connect an integration's action to an event type and
    it fires whenever that event happens — the same subscribe-to-an-event model webhooks
    and email use. The provider runs directly (no publisher), so there's no channel indirection.
    """

    def __init__(self, group_id: UUID4) -> None:
        super().__init__(group_id, cast(Any, None))  # runs provider actions directly; no publisher

    def get_subscribers(self, event: Event) -> list[dict]:
        if event.event_type == EventTypes.webhook_task or _platform_event(event):
            return []

        from marvin.db.models.groups.integration_event_subscriptions import IntegrationEventSubscriptionModel
        from marvin.db.models.groups.integrations import IntegrationModel

        event_name = event.event_type.name
        subs: list[dict] = []
        with self.ensure_session() as session:
            rows = (
                session.query(IntegrationEventSubscriptionModel)
                .filter(
                    IntegrationEventSubscriptionModel.group_id == self.group_id,
                    IntegrationEventSubscriptionModel.event_type == event_name,
                    IntegrationEventSubscriptionModel.enabled.is_(True),
                )
                .all()
            )
            # A connection's "working again" notice also goes to every route that delivered its alert.
            from marvin.services.integrations.errors import resolved_channel_rows

            known = {row.id for row in rows}
            rows += [
                row
                for row in resolved_channel_rows(session, self.group_id, event, IntegrationEventSubscriptionModel, "integration")
                if row.id not in known
            ]
            for row in rows:
                integ = session.get(IntegrationModel, row.integration_id)
                if not integ or not integ.enabled:
                    continue
                # Snapshot everything needed so publish_to_subscribers is session-independent.
                subs.append(
                    {
                        "integration_id": integ.id,
                        "name": integ.name,
                        "provider": integ.provider,
                        "config": integ.config or {},
                        "secret_ref": integ.secret_ref,
                        "action": row.action,
                        "args": row.args or {},
                    }
                )
        if subs:
            self.logger.debug(f"event:{event_name} → {len(subs)} integration action(s)")
        return subs

    def publish_to_subscribers(self, event: Event, subscribers: list[dict]) -> None:
        if not subscribers:
            return

        try:
            from marvin.services.integrations import get_provider
        except ImportError:
            return
        from marvin.services.integrations import errors
        from marvin.services.integrations.arg_secrets import mark_authored, resolve_arg_secrets, resolved_values
        from marvin.services.integrations.invoke import (
            action_context,
            connection_secret,
            raise_if_refused,
            requires_a_person,
            run_provider_action,
        )

        ctx_data = self._event_context(event)
        # Loop guard: delivering an integration alert never opens, bumps or resolves one — a broken
        # Slack connection must not alert about itself through itself.
        track = event.event_type.name not in errors.ALERT_EVENTS
        for sub in subscribers:
            try:
                provider = get_provider(sub["provider"])
            except KeyError:
                self.logger.warning(f"integration provider '{sub['provider']}' not installed; skipping")
                continue
            if requires_a_person(provider, sub["action"]):
                # Nobody is there to approve a run an event starts (a row stored before this was refused, or by a preset).
                self.logger.warning(f"integration '{sub['name']}' action '{sub['action']}' needs a person's approval; not run on an event")
                continue
            secret = connection_secret(sub["secret_ref"], self.group_id)
            args = self._template(sub["args"], ctx_data)
            hidden = [secret]
            try:
                # {{SLUG}} → the workspace secret, only where the subscription's author wrote it (never from the event's text)
                resolved = resolve_arg_secrets(mark_authored(sub["args"], args), self.group_id, marked_only=True, keep_unknown=True)
                hidden += resolved_values(args, resolved)
                context = action_context(sub["config"], secret, logger=self.logger)
                out = run_provider_action(provider, sub["action"], resolved, context, approved=False)
                raise_if_refused(provider, sub["action"], out)
                self.logger.info(f"integration '{sub['name']}' ran '{sub['action']}' on {event.event_type.name}")
            except Exception as e:  # noqa: BLE001 — one action failing must not affect the others
                detail = errors.redact(str(e), errors.secret_values(*hidden))
                self.logger.warning(f"integration '{sub['name']}' action '{sub['action']}' failed: {detail}")
                if track:
                    # An action that hands work off (a site rebuild's deploy): the hand-off failed, which is what Results shows.
                    self._record_hand_off(sub, provider, args, ctx_data, error=detail)
                    # Connection scope: the provider's notify only — no entry to review, nothing to retry.
                    errors.connection_failed(
                        self.group_id, sub.get("integration_id"), provider, sub["action"], e, source="subscription", secrets=tuple(hidden)
                    )
                continue
            if track:  # an action that hands work off: it is in flight now, until the other side reports back
                self._record_hand_off(sub, provider, args, ctx_data, out=out if isinstance(out, dict) else {})
                errors.connection_succeeded(self.group_id, sub.get("integration_id"))

    def _record_hand_off(self, sub: dict, provider, args: dict, ctx_data: dict, *, out: dict | None = None, error: str | None = None) -> None:
        """Keep the hand-off an event subscription just made (Settings › Automation › Results), as a workflow's integration step does:
        no workflow, and an entry only when the event is about one. Never raises."""
        from marvin.services import automation_results

        entry_id = ctx_data.get("entry_id") or (ctx_data.get("entity_id") if ctx_data.get("entity_type") == "entry" else None)
        automation_results.track_direct(
            self.group_id, sub.get("integration_id"), provider, sub["action"], args, out=out, error=error, event={"entry_id": entry_id}
        )

    def _event_context(self, event: Event) -> dict:
        """{{placeholder}} values for action args: the names email templates use (build_event_variables), an unset field
        as empty, the camelCase spellings of the fields, `message`, and `title` for an entry."""
        from marvin.services.events.event_variables import build_event_variables

        data: dict = {}
        try:
            data = build_event_variables(event)
            if event.document_data is not None:
                for by_alias in (False, True):
                    for key, value in jsonable_encoder(event.document_data, by_alias=by_alias).items():
                        data.setdefault(key, "" if value is None else value)
        except Exception as e:  # noqa: BLE001 — templating context is best-effort
            self.logger.warning(f"integration placeholders for {event.event_type.name} could not all be built: {e}")
        data.setdefault("event_type", event.event_type.name)
        if event.entity_id is not None:
            data.setdefault("entity_id", str(event.entity_id))
        if event.entity_type is not None:
            data.setdefault("entity_type", event.entity_type)
        if event.message:
            body = "" if event.message.body == "generic" else event.message.body  # "generic" stands for no body
            data["message_body"] = body
            data.setdefault("message", body or event.message.title)  # never blank: a chat post refuses an empty message
        if "entry_title" in data:
            data.setdefault("title", data["entry_title"])
        return data

    @staticmethod
    def _template(args: dict, ctx: dict):
        """Substitute {{field}} placeholders in string args with event-context values."""
        import re

        def render(value):
            if isinstance(value, str):
                return re.sub(r"\{\{\s*(\w+)\s*\}\}", lambda m: str(ctx.get(m.group(1), m.group(0))), value)
            if isinstance(value, dict):
                return {k: render(v) for k, v in value.items()}
            if isinstance(value, list):
                return [render(v) for v in value]
            return value

        return {k: render(v) for k, v in (args or {}).items()}
