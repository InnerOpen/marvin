"""Fixtures and helpers that several test modules share, first written for ``test_workflow_approvals_api``."""

import pytest

pytest.importorskip("marvin_integration_sdk", reason="integrations SDK not installed (optional feature)")

import uuid  # noqa: E402

from marvin.app import app  # noqa: E402
from marvin.db.models.users.roles import WorkspaceRole  # noqa: E402
from tests._workflow_library import _entry_doc, _fire  # noqa: E402
from tests._workflow_library_api import ws  # noqa: F401, E402

APPROVALS = "/api/automations/approvals"


@pytest.fixture(autouse=True)
def runs_cleared(ws):  # noqa: F811
    """This workspace fixture doesn't expect runs: clear them (and the approvals) before it deletes the workspace."""
    yield
    from marvin.db.models.groups.automation_executions import AutomationActionExecutionModel, AutomationExecutionModel
    from marvin.db.models.groups.workflow_approvals import WorkflowApprovalModel

    ws.session.rollback()
    from marvin.db.models.users.users import Users

    for model in (WorkflowApprovalModel, AutomationActionExecutionModel, AutomationExecutionModel):
        ws.session.query(model).filter(model.group_id == ws.gid).delete(synchronize_session=False)
    from marvin.db.models.platform.event_log import EventLogModel

    editors = [u.id for u in ws.session.query(Users).filter(Users.group_id == ws.gid, Users.username.like("ed-%"))]
    if editors:  # the events their decision sent hold them
        ws.session.query(EventLogModel).filter(EventLogModel.user_id.in_(editors)).delete(synchronize_session=False)
        ws.session.query(Users).filter(Users.id.in_(editors)).delete(synchronize_session=False)
    ws.session.commit()


def _waiting_run(ws):  # noqa: F811
    from marvin.db.models.groups.automations import WorkspaceAutomationModel
    from marvin.db.models.platform import EntryTypes
    from marvin.db.models.platform.entries import Entries

    definition = {
        "trigger": {"type": "event", "event": "entry_published"},
        "actions": [
            {"kind": "approval", "id": "ok", "message": "Feature “${entry.title}”?"},
            {"kind": "entry", "op": "set_metadata", "metadata": {"decision": "${steps.ok.output.decision}"}},
        ],
    }
    ws.session.add(
        WorkspaceAutomationModel(session=ws.session, group_id=ws.gid, name="Sign-off", slug="sign-off", enabled=True, definition=definition)
    )
    entry_type = ws.session.query(EntryTypes).filter_by(group_id=ws.gid, slug="campaign").one()
    entry = Entries(
        session=ws.session,
        group_id=ws.gid,
        entry_type_id=entry_type.id,
        title="Spring sale",
        slug=f"spring-{uuid.uuid4().hex[:6]}",
        status="published",
    )
    ws.session.add(entry)
    ws.session.commit()
    _fire(ws, "entry_published", _entry_doc(entry), entity=entry.id, entity_type="entry")
    return entry


def _sign_in_as_real_editor(ws):  # noqa: F811
    """A real user (a decision records who decided), signed in as an EDITOR of the workspace."""
    from types import SimpleNamespace

    from marvin.core.dependencies import get_current_user
    from marvin.db.models.users.roles import PlatformRole
    from marvin.db.models.users.users import Users

    uid = uuid.uuid4()
    marker = uid.hex[:8]
    ws.session.execute(
        Users.__table__.insert().values(
            id=uid, group_id=ws.gid, username=f"ed-{marker}", email=f"ed-{marker}@t.test", full_name="Ed", password="x",
            is_superuser=False, platform_role="NONE", auth_method="MARVIN",
        )
    )  # fmt: skip
    ws.session.commit()
    role = WorkspaceRole.EDITOR
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=uid, group_id=ws.gid, active_group_id=ws.gid, admin=False, is_superuser=False, platform_role=PlatformRole.NONE,
        workspace_memberships=[SimpleNamespace(group_id=ws.gid, workspace_role=role)],
        get_workspace_role=lambda group_id: role if str(group_id) == str(ws.gid) else None,
    )  # fmt: skip
    return uid


def _resume_inline(ws, monkeypatch):  # noqa: F811
    """A decision's run goes on in a thread of its own, on a session of its own; here that thread runs when it starts (on a
    fresh session, as a real one would have), so the test can look at what the run did."""
    import contextlib

    from marvin.db import db_setup
    from marvin.services.automation import approvals

    @contextlib.contextmanager
    def fresh_session():
        session = db_setup.SessionLocal()
        try:
            yield session
        finally:
            session.close()

    class _Inline:
        def __init__(self, target, args=(), **_):
            self.target, self.args = target, args

        def start(self):
            self.target(*self.args)

    monkeypatch.setattr(approvals.threading, "Thread", _Inline)
    monkeypatch.setattr("marvin.db.db_setup.session_context", fresh_session)
