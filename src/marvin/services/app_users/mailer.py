"""The emails a site's sign-in sends. One function, so tests replace it and never touch SMTP.

The links are credentials, so they go straight to the person through the platform's own sender, in built-in wording: never the
event bus (whose events reach webhooks, integrations and the Event Log) and never a workspace's template or SMTP profile.
"""

import logging

from markupsafe import Markup, escape

logger = logging.getLogger(__name__)

_KINDS = {
    "invite": ("You are invited", "Create your account", "Create account", "Follow the link to choose a password. It works once."),
    "welcome": ("Welcome", "Your account is ready", "Sign in", "Sign in with the email and password you chose."),
    "reset": ("Reset your password", "Password reset request", "Choose a new password", "If you didn't ask for this, you can ignore this email."),
}


def deliver(kind: str, to: str, link: str, workspace_name: str) -> bool:
    """Email `link` to `to`. Returns whether it was handed to the mail server; never raises."""
    from marvin.services.email.email_service import EmailService, EmailTemplate

    subject, header, button, bottom = _KINDS[kind]
    try:
        template = EmailTemplate(
            subject=f"{subject} - {workspace_name}",
            header_text=header,
            message_top=Markup(f"This is about your account on {escape(workspace_name)}."),
            message_bottom=Markup(escape(bottom)),
            button_link=link,
            button_text=button,
        )
        return EmailService().send_email(to, template)
    except Exception:
        logger.exception("site sign-in email (%s) could not be sent", kind)
        return False
