"""A legacy form's submission count goes up in the database, not from the value the request read."""

import asyncio
import uuid
from types import SimpleNamespace

from fastapi import BackgroundTasks
from sqlalchemy import update

from marvin.db.db_setup import session_context
from marvin.db.models.groups import Groups
from marvin.db.models.platform.form_submissions import FormSubmissions
from marvin.db.models.platform.forms import Forms
from marvin.routes.publish import forms_controller
from marvin.services.content_validator import ContentValidator


def test_a_submission_arriving_meanwhile_is_still_counted(db_session, monkeypatch):
    tag = uuid.uuid4().hex[:8]
    group = Groups(session=db_session, name=f"count-{tag}", slug=f"count-{tag}")
    db_session.add(group)
    db_session.flush()
    form = Forms(
        session=db_session,
        group_id=group.id,
        name="Contact",
        slug="contact",
        status="published",
        schema_json={"fields": [{"key": "email", "label": "Email", "type": "text"}]},
    )
    db_session.add(form)
    db_session.commit()

    def another_submission_lands(self, schema, data):
        with session_context() as other:
            other.execute(update(Forms).where(Forms.id == form.id).values(submissions_count=Forms.submissions_count + 1))
            other.commit()

    monkeypatch.setattr(ContentValidator, "validate_form_submission", another_submission_lands)
    perms = SimpleNamespace(require_any_permission=lambda *args: None)
    request = SimpleNamespace(headers={}, client=SimpleNamespace(host="203.0.113.7"))
    try:
        asyncio.run(
            forms_controller.submit_form(
                group.slug,
                form.slug,
                {"email": "a@b.test"},
                request,
                BackgroundTasks(),
                context=(SimpleNamespace(id=uuid.uuid4()), group, perms),
                session=db_session,
            )
        )
        db_session.expire_all()
        assert db_session.get(Forms, form.id).submissions_count == 2
    finally:
        db_session.rollback()
        db_session.query(FormSubmissions).filter_by(group_id=group.id).delete()
        db_session.query(Forms).filter_by(group_id=group.id).delete()
        db_session.query(Groups).filter_by(id=group.id).delete()
        db_session.commit()
