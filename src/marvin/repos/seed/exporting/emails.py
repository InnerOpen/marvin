"""Exports a workspace's email and notification setup."""

from typing import Any


class EmailExport:
    """SMTP profiles, templates, subscriptions and notification routes."""

    def _export_smtp_profiles(self) -> list[dict[str, Any]]:
        """SMTP connections. The password lives in the secrets section, referenced by secretRef."""
        from marvin.db.models.groups.smtp_profiles import WorkspaceSMTPProfileModel

        return [
            {
                "name": r.name,
                "host": r.host,
                "port": r.port,
                "username": r.username,
                "secretRef": r.secret_ref,
                "fromName": r.from_name,
                "fromEmail": r.from_email,
                "authStrategy": r.auth_strategy,
                "isActive": r.is_active,
            }
            for r in self._group_rows(WorkspaceSMTPProfileModel, order_col="name")
        ]

    def _export_email_templates(self) -> list[dict[str, Any]]:
        """Workspace email templates (keyed by template_type on restore)."""
        from marvin.db.models.groups.email_templates import EmailTemplateModel

        return [
            {
                "templateType": r.template_type,
                "name": r.name,
                "description": r.description,
                "subject": r.subject,
                "customHtml": r.custom_html,
                "bodyMarkdown": r.body_markdown,
                "availableVariables": r.available_variables,
                "enabled": r.enabled,
            }
            for r in self._group_rows(EmailTemplateModel, order_col="template_type")
        ]

    def _export_email_subscriptions(self) -> list[dict[str, Any]]:
        """Email event subscriptions. The template FK is exported as its type for re-resolution."""
        from marvin.db.models.groups.email_event_subscriptions import EmailEventSubscriptionModel
        from marvin.db.models.groups.email_templates import EmailTemplateModel

        out = []
        for r in self._group_rows(EmailEventSubscriptionModel, order_col="event_type"):
            template = self.repos.session.query(EmailTemplateModel).filter(EmailTemplateModel.id == r.template_id).first()
            out.append(
                {
                    "templateType": template.template_type if template else None,
                    "templateName": template.name if template else None,
                    "eventType": r.event_type,
                    "recipientType": r.recipient_type,
                    "recipientField": r.recipient_field,
                    "recipientEmail": r.recipient_email,
                    "enabled": r.enabled,
                }
            )
        return out

    def _export_notifications(self) -> dict[str, Any] | None:
        """Where the workspace's alerts go (Settings → Automation → Notifications). A route's connection travels
        as its slug; None when the workspace never changed the defaults."""
        from marvin.db.models.groups.integrations import IntegrationModel
        from marvin.db.models.groups.preferences import GroupPreferencesModel

        prefs = self.repos.session.query(GroupPreferencesModel).filter_by(group_id=self.repos.group_id).first()
        stored = prefs.notifications_json if prefs is not None else None
        if not stored:
            return None
        slugs = {str(row.id): row.slug for row in self._group_rows(IntegrationModel)}
        routes = [
            {
                "integrationSlug": slugs.get(str(route.get("integration_id"))),
                "action": route.get("action"),
                "args": route.get("args") or {},
                "enabled": route.get("enabled", True),
                "kinds": route.get("kinds"),
            }
            for route in stored.get("routes") or []
        ]
        return {
            "types": stored.get("types") or {},
            "email": stored.get("email") or {},
            "routes": routes,
            "integrationReminderHours": prefs.integration_alert_reminder_hours,
        }
