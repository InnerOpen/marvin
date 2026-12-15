"""Restores a workspace's email and notification setup."""

from typing import Any


class EmailRestore:
    """SMTP profiles, templates, subscriptions, notification routes and the owner's invitation."""

    def _import_smtp_profiles(self, rows: list[dict[str, Any]]) -> int:
        from marvin.db.models.groups.smtp_profiles import WorkspaceSMTPProfileModel

        # secret_ref is carried verbatim; it names the SMTP-password secret restored in the secrets
        # section under the same slug, so it resolves even though the profile gets a new id.
        return self._import_simple(
            WorkspaceSMTPProfileModel,
            "name",
            rows,
            lambda d: (
                d.get("name"),
                {
                    "host": d.get("host"),
                    "port": d.get("port", 587),
                    "username": d.get("username"),
                    "secret_ref": d.get("secretRef"),
                    "from_name": d.get("fromName"),
                    "from_email": d.get("fromEmail"),
                    "auth_strategy": d.get("authStrategy", "TLS"),
                    "is_active": d.get("isActive", False),
                },
            ),
        )

    def _import_email_templates(self, rows: list[dict[str, Any]]) -> int:
        from marvin.db.models.groups.email_templates import EmailTemplateModel

        return self._import_simple(
            EmailTemplateModel,
            "template_type",
            rows,
            lambda d: (
                d.get("templateType"),
                {
                    "name": d.get("name", d.get("templateType")),
                    "description": d.get("description"),
                    "subject": d.get("subject", ""),
                    "custom_html": d.get("customHtml"),
                    "body_markdown": d.get("bodyMarkdown"),
                    "available_variables": d.get("availableVariables"),
                    "enabled": d.get("enabled", True),
                },
            ),
        )

    def _import_email_subscriptions(self, rows: list[dict[str, Any]]) -> int:
        if not self.repos.group_id or not rows:
            return 0
        from marvin.db.models.groups.email_event_subscriptions import EmailEventSubscriptionModel
        from marvin.db.models.groups.email_templates import EmailTemplateModel

        count = 0
        for d in rows:
            try:
                template = None
                if d.get("templateType"):
                    template = (
                        self.repos.session.query(EmailTemplateModel)
                        .filter(EmailTemplateModel.group_id == self.repos.group_id, EmailTemplateModel.template_type == d["templateType"])
                        .first()
                    )
                if template is None and d.get("templateName"):
                    template = (
                        self.repos.session.query(EmailTemplateModel)
                        .filter(EmailTemplateModel.group_id == self.repos.group_id, EmailTemplateModel.name == d["templateName"])
                        .first()
                    )
                if template is None:
                    self.logger.warning(f"Email subscription skipped — template '{d.get('templateType')}' not found")
                    continue

                existing = (
                    self.repos.session.query(EmailEventSubscriptionModel)
                    .filter(
                        EmailEventSubscriptionModel.group_id == self.repos.group_id,
                        EmailEventSubscriptionModel.template_id == template.id,
                        EmailEventSubscriptionModel.event_type == d.get("eventType"),
                        EmailEventSubscriptionModel.recipient_type == d.get("recipientType"),
                        EmailEventSubscriptionModel.recipient_field == d.get("recipientField"),
                        EmailEventSubscriptionModel.recipient_email == d.get("recipientEmail"),
                    )
                    .first()
                )
                if existing:
                    if not self._overwrite:
                        continue
                    existing.enabled = d.get("enabled", True)
                else:
                    self.repos.session.add(
                        EmailEventSubscriptionModel(
                            session=self.repos.session,
                            group_id=self.repos.group_id,
                            template_id=template.id,
                            event_type=d.get("eventType"),
                            recipient_type=d.get("recipientType"),
                            recipient_field=d.get("recipientField"),
                            recipient_email=d.get("recipientEmail"),
                            enabled=d.get("enabled", True),
                        )
                    )
                self.repos.session.commit()
                count += 1
            except Exception as e:
                self.repos.session.rollback()
                self.logger.error(f"Failed to import email subscription: {e}")
                self._record("email_subscriptions", d.get("templateType") or d.get("templateName"), e)
        return count

    def _import_notifications(self, data: dict[str, Any] | None) -> int:
        """Where the workspace's alerts go. Existing settings are left alone unless overwrite; a route whose
        connection isn't in the workspace is skipped."""
        if not self.repos.group_id or not data:
            return 0
        import uuid

        from marvin.db.models.groups.integrations import IntegrationModel
        from marvin.db.models.groups.preferences import GroupPreferencesModel

        prefs = self.repos.session.query(GroupPreferencesModel).filter_by(group_id=self.repos.group_id).first()
        if prefs is None or (prefs.notifications_json and not self._overwrite):
            return 0
        ids = {
            row.slug: str(row.id) for row in self.repos.session.query(IntegrationModel).filter(IntegrationModel.group_id == self.repos.group_id).all()
        }
        routes = []
        for route in data.get("routes") or []:
            integration_id = ids.get(route.get("integrationSlug"))
            if integration_id is None:
                self.logger.warning(f"Notification route skipped — integration '{route.get('integrationSlug')}' not found")
                continue
            routes.append(
                {
                    "id": str(uuid.uuid4()),
                    "integration_id": integration_id,
                    "action": route.get("action"),
                    "args": route.get("args") or {},
                    "enabled": route.get("enabled", True),
                    **({"kinds": route["kinds"]} if isinstance(route.get("kinds"), list) else {}),
                }
            )
        try:
            prefs.notifications_json = {"types": data.get("types") or {}, "email": data.get("email") or {}, "routes": routes}
            if isinstance(data.get("integrationReminderHours"), int):
                prefs.integration_alert_reminder_hours = data["integrationReminderHours"]
            self.repos.session.commit()
        except Exception as e:
            self.repos.session.rollback()
            self.logger.error(f"Failed to import notification settings: {e}")
            self._record("notifications", None, e)
            return 0
        return 1

    def _send_owner_invitation(self, owner_email: str, workspace) -> None:
        """Create an owner-level invitation token and send it via email.

        Args:
            owner_email: Email address to send the invitation to
            workspace: The workspace GroupRead object
        """
        from marvin.core.config import get_app_settings
        from marvin.core.security import url_safe_token
        from marvin.schemas.group.invite_token import InviteTokenSave
        from marvin.services.email.email_senders import email_ready
        from marvin.services.email.email_service import EmailService

        settings = get_app_settings()

        # Sent by the platform's sender (the platform's SMTP settings)
        if not email_ready():
            self.logger.warning(f"SMTP not enabled - cannot send owner invitation to {owner_email}")
            self.logger.info(f"Owner invitation token should be created manually for: {owner_email}")
            return

        # An owner invitation, good for one sign-up
        token_data = InviteTokenSave(
            token=url_safe_token(),
            group_id=self.repos.group_id,
            uses_left=1,
            workspace_role="OWNER",
        )

        created_token = self.repos.group_invite_tokens.create(token_data)
        registration_url = f"{settings.BASE_URL}/register?token={created_token.token}"

        # Send invitation email
        try:
            email_service = EmailService()
            success = email_service.send_invitation(
                recipient_address=owner_email,
                invitation_url=registration_url,
                group_id=str(self.repos.group_id) if self.repos.group_id else None,
            )

            if success:
                self.logger.info(f"✓ Owner invitation email sent to {owner_email}")
                return
            self.logger.warning(f"✗ Failed to send owner invitation email to {owner_email}")
        except Exception as e:
            self.logger.error(f"✗ Error sending owner invitation email: {e}")
        # Logged only when the email didn't go out: the link grants OWNER, and this is then the one way to get it.
        self.logger.warning(f"Please share the registration link with {owner_email} yourself: {registration_url}")
