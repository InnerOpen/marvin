"""
Platform email endpoints — workspace-scoped email operations.
"""

from fastapi import APIRouter, Header, HTTPException, status
from pydantic import UUID4, BaseModel, EmailStr

from marvin.routes._base import BaseUserController, controller
from marvin.routes._base.checks import require_workspace_admin
from marvin.schemas.admin.email import EmailSuccess, EmailTest
from marvin.services.email.email_service import EmailService

router = APIRouter(prefix="/email")


class TemplateTestRequest(BaseModel):
    recipient_email: EmailStr
    variables: dict = {}


@controller(router)
class PlatformEmailController(BaseUserController):
    @router.post("/test", response_model=EmailSuccess)
    def send_test_email(
        self,
        data: EmailTest,
        accept_language: str | None = Header(default=None),
    ) -> EmailSuccess:
        """Send a test email. Uses provided subject/message if given, otherwise generic defaults."""
        require_workspace_admin(self.user, self.group_id)
        from marvin.services.email.email_service import EmailTemplate

        email_service = EmailService(locale=accept_language, group_id=str(self.group_id))
        try:
            if data.subject or data.message:
                from marvin.services.secrets.resolver import resolve

                subject = resolve(data.subject or "Test Email", self.group_id, allow_secrets=False)
                message = resolve(data.message or "This is a test email.", self.group_id, allow_secrets=False)
                template = EmailTemplate(
                    subject=subject,
                    header_text=subject,
                    message_top=message,
                    button_link=str(self.settings.BASE_URL),
                    button_text="Open Marvin",
                )
                success = email_service.send_email(data.email, template)
            else:
                success = email_service.send_test_email(data.email)
            if not success:
                return EmailSuccess(success=False, error="Email service returned failure without exception.")
        except Exception as e:
            self.logger.error(f"Test email failed: {e}")
            return EmailSuccess(success=False, error=str(e))
        return EmailSuccess(success=True)

    @router.get("/template-vars")
    def list_template_vars(self, template_type: str | None = None) -> dict:
        """Return available per-send variables and required vars for a template type."""
        from marvin.services.email.system_templates import get_required_vars
        from marvin.services.email.template_variables import TEMPLATE_VARS, get_vars_for_type

        return {
            "context_vars": get_vars_for_type(template_type),
            "required_vars": get_required_vars(template_type or ""),
            "available_types": list(TEMPLATE_VARS.keys()),
        }

    @router.get("/templates/{template_id}")
    def get_template(self, template_id: UUID4):
        """Get a template by ID — workspace template or system template."""
        from sqlalchemy import or_, select

        from marvin.db.db_setup import session_context
        from marvin.db.models.groups.email_templates import EmailTemplateModel
        from marvin.schemas.group.email_template import EmailTemplateRead

        with session_context() as session:
            template = session.execute(
                select(EmailTemplateModel).where(
                    EmailTemplateModel.id == template_id,
                    or_(
                        EmailTemplateModel.group_id == self.group_id,
                        EmailTemplateModel.group_id.is_(None),
                    ),
                )
            ).scalar_one_or_none()
            if not template:
                raise HTTPException(status_code=404, detail="Template not found.")
            return EmailTemplateRead.model_validate(template)

    @router.patch("/templates/{template_id}")
    def update_template(self, template_id: UUID4, data: dict):
        """Update a workspace template. Cannot update system templates."""
        require_workspace_admin(self.user, self.group_id)
        from pydantic import ValidationError
        from sqlalchemy import select

        from marvin.db.models.groups.email_templates import EmailTemplateModel
        from marvin.schemas.group.email_template import EmailTemplateUpdate
        from marvin.services.email.template_admin import update_workspace_template

        template = self.session.execute(
            select(EmailTemplateModel.id).where(EmailTemplateModel.id == template_id, EmailTemplateModel.group_id == self.group_id)
        ).scalar_one_or_none()
        if not template:
            raise HTTPException(status_code=404, detail="Template not found or not editable.")

        # The body stays a free-form object (this route's published schema); its values are checked here.
        allowed = {"name", "description", "subject", "body_markdown", "custom_html", "enabled"}
        try:
            given = {key: None if value == "" else value for key, value in data.items() if key in allowed}
            changes = EmailTemplateUpdate.model_validate(given).model_dump(exclude_unset=True)
        except ValidationError as e:
            first = e.errors()[0]
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"{first['loc'][0]}: {first['msg']}") from e
        # A blank name or subject is kept as written, as the workspace route keeps it.
        changes.update({key: "" for key in ("name", "subject") if data.get(key) == ""})
        if "template_type" in data:
            changes["template_type"] = data["template_type"] or None
        return update_workspace_template(
            self.session, template_id, changes, group_id=self.group_id, event_bus=self.event_bus, user_id=self.user.id if self.user else None
        )

    @router.post("/templates/{template_id}/test")
    def send_template_test_email(self, template_id: UUID4, data: TemplateTestRequest) -> dict:
        """Send a test email using a specific workspace template with its subject and body."""
        require_workspace_admin(self.user, self.group_id)
        from sqlalchemy import or_, select

        from marvin.db.models.groups.email_templates import EmailTemplateModel
        from marvin.services.email.template_admin import sample_variables, send_template_test

        template = self.session.execute(
            select(EmailTemplateModel).where(
                EmailTemplateModel.id == template_id,
                or_(EmailTemplateModel.group_id == self.group_id, EmailTemplateModel.group_id.is_(None)),  # or a system one
            )
        ).scalar_one_or_none()
        if not template:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Email template not found.")

        variables = sample_variables(str(self.settings.BASE_URL), data.recipient_email, self.group.name, data.variables)
        return send_template_test(EmailService(group_id=str(self.group_id)), template, data.recipient_email, variables)
