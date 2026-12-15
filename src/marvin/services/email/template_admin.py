"""Changing and test-sending an email template: one implementation behind the workspace email-template routes, the older
`/platform/email/templates` ones and the admin's system-template test. Each route still finds its own row and refuses
what it refuses."""

from types import SimpleNamespace

from fastapi import HTTPException, status

from marvin.core.root_logger import get_logger
from marvin.db.models.groups.email_templates import EmailTemplateModel
from marvin.schemas.group.email_template import EmailTemplateRead
from marvin.services.email.email_service import EmailService
from marvin.services.event_bus_service.event_types import EventEmailTemplateData, EventOperation, EventTypes

logger = get_logger(__name__)

CLEARABLE_FIELDS = frozenset({"description", "body_markdown", "custom_html", "available_variables"})
"""Columns a blank value empties. The others (name, subject, enabled, template_type) always hold something."""

PASSWORD_RESET_REFUSAL = "The password reset email is the platform's own; a workspace template can't replace it."


def _refused(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=detail)


def update_workspace_template(session, template_id, changes: dict, *, group_id, event_bus, user_id) -> EmailTemplateRead:
    """Apply `changes` (column: value) to this workspace's template, which the caller has already found, and announce it."""
    if changes.get("template_type") == "password_reset":
        raise _refused(PASSWORD_RESET_REFUSAL)
    row = session.get(EmailTemplateModel, template_id)
    for column, value in changes.items():
        if column in CLEARABLE_FIELDS:
            value = None if value == "" else value
        elif value is None:
            raise _refused(f"{column} can't be empty.")
        setattr(row, column, value)
    session.commit()
    session.refresh(row)
    updated = EmailTemplateRead.model_validate(row)
    event_bus.dispatch(
        integration_id="email_template_management",
        group_id=group_id,
        event_type=EventTypes.email_template_updated,
        document_data=EventEmailTemplateData(
            operation=EventOperation.update,
            template_id=str(template_id),
            template_type=updated.template_type,
            system_template=False,
            workspace_id=group_id,
        ),
        message=f"Email template updated: {updated.name}",
        user_id=user_id,
    )
    return updated


def sample_variables(base_url: str, recipient: str, workspace_name: str, overrides: dict | None = None) -> dict:
    """A value for every variable a system template type uses, so a test reads like the real email; `overrides` win."""
    return {
        "workspace_name": workspace_name,
        "inviter_name": "A Teammate",
        "invitee_email": recipient,
        "email": recipient,
        "email_address": recipient,
        "username": "testuser",
        "first_name": "Test",
        "expiry_hours": "24",
        "button_link": base_url,
        "login_url": base_url,
        "action_url": base_url,
        "invitation_url": f"{base_url}/register?token=test",
        "reset_url": f"{base_url}/reset-password/?token=test",
        "title": "Test Notification",
        "message": "This is a test notification message.",
        "message_title": "Test Email",
        "message_body": "This is a test email from Marvin.",
        **(overrides or {}),
    }


def render_template_preview(
    email_service: EmailService, group_id, variables: dict, *, template_type: str, subject: str, body_markdown: str | None, custom_html: str | None
) -> tuple[str, str]:
    """``(subject, html)`` of a template as it stands in the editor, rendered as a send renders it (`render_db_template`).
    Nothing is stored. Like a test send, a missing required variable is not a refusal."""
    draft = SimpleNamespace(
        template_type=template_type, group_id=group_id, subject=subject, body_markdown=body_markdown, custom_html=custom_html, name="Preview"
    )
    return email_service.render_db_template(draft, variables, require_vars=False)


def send_template_test(email_service: EmailService, template, recipient: str, variables: dict) -> dict:
    """Send `template` to `recipient` and answer as the test routes do. A test shows the template as it is: a missing
    required variable is a warning beside the sent email, not a refusal."""
    warning = None
    try:
        try:
            sent = email_service._send_db_template(recipient, template, variables)
        except ValueError as e:
            warning = str(e)
            sent = email_service._send_db_template(recipient, template, variables, require_vars=False)
    except Exception as e:
        logger.error(f"Template test email failed: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e)) from e
    if not sent:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to send test email. Check SMTP configuration.")
    result = {"message": f"Test email sent to {recipient}"}
    if warning:
        result["warning"] = f"Some required variables were missing from the template: {warning}"
    return result
