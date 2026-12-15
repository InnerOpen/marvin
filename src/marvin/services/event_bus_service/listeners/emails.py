"""Sends the email templates subscribed to events."""

from typing import Any

from marvin.services.event_bus_service.event_types import Event, EventTypes

from .base import EventListenerBase, _platform_event


class EmailEventListener(EventListenerBase):
    """
    Event listener that fires email templates when a matching event occurs.

    Reads EmailEventSubscription rows for the group, resolves recipients,
    and sends email via EmailService._send_db_template.  When no workspace
    subscription exists for an event that has a system template mapping, a
    VirtualEmailSubscription pointing to the system template is used instead.
    """

    def __init__(self, group_id) -> None:
        from ..publisher import ConsolePublisher

        super().__init__(group_id, ConsolePublisher())

    def get_subscribers(self, event: Event) -> list[Any]:
        from marvin.services.email.system_email_events import SENT_DIRECTLY, get_template_type_for_event, system_email_route

        if event.event_type == EventTypes.webhook_task:
            return []

        name = event.event_type.name
        # A platform event (a sign-up, a password reset…) is the platform's, not the workspace it's stored under:
        # none of the workspace's subscriptions hears it — only Marvin's own email for it (the welcome email).
        platform = _platform_event(event)

        with self.ensure_repos(self.group_id) as repos:
            # A platform event dispatched with no workspace (backup_failed) has no workspace subscribers: the
            # repository only scopes by group when it has one, and would otherwise match every workspace's.
            workspace_subs = (
                repos.email_event_subscriptions.multi_query({"event_type": name, "enabled": True}) if self.group_id and not platform else []
            )
            # A connection's "working again" notice also goes to every email route that delivered its alert.
            from marvin.db.models.groups.email_event_subscriptions import EmailEventSubscriptionModel
            from marvin.services.integrations.errors import resolved_channel_rows

            delivered = resolved_channel_rows(repos.session, self.group_id, event, EmailEventSubscriptionModel, "email")
            if delivered:
                known = {sub.id for sub in workspace_subs}
                workspace_subs = [*workspace_subs, *(row for row in delivered if row.id not in known)]

            # Marvin's own email for the event (invitation, welcome): a connected workspace template of its type
            # replaces it — and then only those send; with none, the enabled system template sends instead of every
            # subscription. One that carries a live link (the invitation) is sent by the code that mints the link,
            # not from here.
            route = system_email_route(repos.session, self.group_id, name)
            if route is None:
                return workspace_subs
            template_type = get_template_type_for_event(name)
            if template_type in SENT_DIRECTLY:
                return []
            self.logger.info(f"EmailEventListener: Marvin's '{template_type}' email for {name} ({len(route)} template(s))")
            return route

    def publish_to_subscribers(self, event: Event, subscribers: list[Any]) -> None:
        from marvin.db.models.groups.email_templates import EmailTemplateModel
        from marvin.services.email.email_service import EmailService
        from marvin.services.events.event_variables import build_event_variables, enrich_variables

        variables = enrich_variables(build_event_variables(event), self.group_id)
        email_service = EmailService(group_id=str(self.group_id))

        with self.ensure_session() as session:
            for sub in subscribers:
                template = session.get(EmailTemplateModel, sub.template_id)
                if template is not None and template.group_id is not None and str(template.group_id) != str(sub.group_id):
                    # Only this workspace's templates or system ones; never another workspace's.
                    template = None
                if template is None or not template.enabled:
                    self.logger.warning(f"EmailEventListener: template {sub.template_id} not found or disabled")
                    continue

                recipients = self._resolve_recipients(sub, variables, session)
                if not recipients:
                    self.logger.info(f"EmailEventListener: no recipients for subscription {sub.id} (event={event.event_type.name})")
                    continue

                for addr in recipients:
                    try:
                        self.logger.info(f"EmailEventListener: sending template '{template.name}' to {addr} for event {event.event_type.name}")
                        email_service._send_db_template(addr, template, variables)
                    except Exception as exc:
                        self.logger.error(
                            f"EmailEventListener: failed sending to {addr} (template={template.name}, event={event.event_type.name}): {exc}"
                        )

    def _resolve_recipients(self, sub: Any, variables: dict, session) -> list[str]:
        match sub.recipient_type:
            case "event_field":
                field = sub.recipient_field
                if field and field in variables:
                    addr = variables[field]
                    if isinstance(addr, str) and addr and "@" in addr:
                        return [addr]
                    self.logger.warning(
                        f"EmailEventListener: event_field '{field}' resolved to non-email value "
                        f"'{addr}' for subscription {sub.id} — possible misconfiguration, skipping"
                    )
                    return []
                return []
            case "specific":
                if not sub.recipient_email:
                    return []
                return [a.strip() for a in sub.recipient_email.split(",") if a.strip()]
            case "admins":
                from marvin.services.workspace_alerts import admin_emails

                return admin_emails(session, self.group_id)
            case _:
                return []
