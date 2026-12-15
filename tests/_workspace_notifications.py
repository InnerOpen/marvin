"""Fixtures and helpers that several test modules share, first written for ``test_workspace_notifications``."""

import uuid
from types import SimpleNamespace

import pytest
import sqlalchemy as sa

from marvin.app import app
from marvin.core.dependencies import get_current_user
from marvin.db.models.users.roles import WorkspaceRole
from marvin.services import workspace_alerts as notes

ROLES = ("owner", "admin", "editor", "author", "viewer")


# ── world ─────────────────────────────────────────────────────────────────────


@pytest.fixture
def world(db_session, monkeypatch):
    """A workspace with one member per role (each with an email address) and another workspace; email is
    captured, never sent."""
    from marvin.db.models.groups import Groups
    from marvin.db.models.groups.alert_incidents import WorkspaceAlertIncidentModel
    from marvin.db.models.groups.integrations import IntegrationModel
    from marvin.db.models.groups.preferences import GroupPreferencesModel
    from marvin.db.models.platform.event_log import EventLogModel
    from marvin.db.models.users.users import Users
    from marvin.db.models.users.workspace_members import WorkspaceMembers

    gid, other = uuid.uuid4(), uuid.uuid4()
    marker = gid.hex[:8]
    for key, g_id in (("ws", gid), ("other", other)):
        group = Groups(session=db_session, name=f"wn-{key}-{marker}", slug=f"wn-{key}-{marker}")
        group.id = g_id
        db_session.add(group)
    db_session.flush()
    for g_id in (gid, other):
        if db_session.query(GroupPreferencesModel).filter_by(group_id=g_id).first() is None:
            db_session.add(GroupPreferencesModel(session=db_session, group_id=g_id))
    users = {}
    for role in ROLES:
        uid = uuid.uuid4()
        users[role] = uid
        db_session.execute(
            sa.insert(Users.__table__).values(
                id=uid,
                group_id=gid,
                full_name=f"{role.title()} Person",
                username=f"{role}-{marker}",
                email=f"{role}-{marker}@example.test",
                password="x",
                auth_method="MARVIN",
                is_superuser=False,
                platform_role="NONE",
                admin=False,
            )
        )
        db_session.execute(
            sa.insert(WorkspaceMembers.__table__).values(id=uuid.uuid4(), user_id=uid, group_id=gid, workspace_role=WorkspaceRole[role.upper()])
        )
    db_session.commit()

    sent: list = []  # (to, subject, html) — the captured SMTP sends
    monkeypatch.setattr(notes, "smtp_ready", lambda session, group_id: True)
    monkeypatch.setattr(
        "marvin.services.email.email_service.EmailService.send_email",
        lambda self, to, template: sent.append((to, template.subject, template.message_top + template.message_bottom)) or True,
    )
    yield SimpleNamespace(gid=gid, other=other, marker=marker, users=users, emails={r: f"{r}-{marker}@example.test" for r in ROLES}, sent=sent)

    app.dependency_overrides.pop(get_current_user, None)
    db_session.rollback()
    from marvin.db.models.groups.integration_errors import IntegrationAlertModel
    from marvin.db.models.platform.scheduled_tasks import ScheduledTaskExecutionLogModel, ScheduledTaskModel

    for model in (WorkspaceAlertIncidentModel, IntegrationAlertModel, ScheduledTaskExecutionLogModel, ScheduledTaskModel, IntegrationModel):
        db_session.query(model).filter(model.group_id.in_([gid, other])).delete(synchronize_session=False)
    db_session.query(EventLogModel).filter(EventLogModel.workspace_id.in_([gid, other])).delete(synchronize_session=False)
    db_session.query(WorkspaceMembers).filter(WorkspaceMembers.group_id == gid).delete(synchronize_session=False)
    db_session.query(Users).filter(Users.id.in_(list(users.values()))).delete(synchronize_session=False)
    db_session.query(GroupPreferencesModel).filter(GroupPreferencesModel.group_id.in_([gid, other])).delete(synchronize_session=False)
    db_session.query(Groups).filter(Groups.id.in_([gid, other])).delete(synchronize_session=False)
    db_session.commit()


def _subjects(world) -> list[str]:
    return [subject for _, subject, _ in world.sent]
