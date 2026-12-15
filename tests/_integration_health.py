"""Fixtures and helpers that several test modules share, first written for ``test_integration_health``."""

import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pytest import fixture

from marvin.app import app
from marvin.core.dependencies import get_current_user
from marvin.db.models.users.roles import PlatformRole, WorkspaceRole
from marvin.services.integrations import INTEGRATIONS_AVAILABLE

NEEDS_SDK = pytest.mark.skipif(not INTEGRATIONS_AVAILABLE, reason="integration routes need marvin_integration_sdk")
API = "/api/groups/integrations"


def _group(db_session, prefix: str):
    from marvin.db.models.groups import Groups

    gid = uuid.uuid4()
    slug = f"{prefix}-{gid.hex[:8]}"
    group = Groups(session=db_session, name=slug, slug=slug)
    group.id = gid
    db_session.add(group)
    db_session.flush()
    return gid, slug


def _workspace(db_session, prefix: str):
    """A workspace with a user, a connection, a workflow and an entry."""
    from marvin.db.models.groups.automations import WorkspaceAutomationModel
    from marvin.db.models.groups.integrations import IntegrationModel
    from marvin.db.models.platform import Entries, EntryTypes
    from marvin.db.models.users.users import Users

    gid, slug = _group(db_session, prefix)
    uid = uuid.uuid4()
    db_session.execute(
        Users.__table__.insert().values(
            id=uid,
            group_id=gid,
            username=slug,
            email=f"{slug}@t.test",
            full_name="Ada Admin",
            password="x",
            is_superuser=False,
            platform_role="NONE",
            auth_method="MARVIN",
        )
    )
    integration = IntegrationModel(session=db_session, group_id=gid, provider="fake_shop", name="Shop", slug="shop", enabled=True, config={})
    db_session.add(integration)
    automation = WorkspaceAutomationModel(
        session=db_session,
        group_id=gid,
        name="List it",
        slug="list-it",
        enabled=True,
        definition={"trigger": {"type": "manual"}, "actions": [{"kind": "integration", "integration": "shop", "action": "create_listing"}]},
    )
    db_session.add(automation)
    et = EntryTypes(session=db_session, group_id=gid, name="Product", slug="product", schema_json={"fields": []})
    et.id = uuid.uuid4()
    db_session.add(et)
    db_session.flush()
    entry = Entries(session=db_session, group_id=gid, entry_type_id=et.id, title="Mug", slug=f"mug-{slug}", data_json={}, status="draft")
    db_session.add(entry)
    db_session.commit()
    return SimpleNamespace(gid=gid, uid=uid, slug=slug, integration=integration, automation=automation, entry_id=entry.id)


def _purge(db_session, ws) -> None:
    from marvin.db.models.groups import Groups
    from marvin.db.models.groups.automation_executions import AutomationActionExecutionModel, AutomationExecutionModel
    from marvin.db.models.groups.automations import WorkspaceAutomationModel
    from marvin.db.models.groups.integration_errors import IntegrationAlertModel, IntegrationRetryModel
    from marvin.db.models.groups.integrations import IntegrationModel
    from marvin.db.models.platform import Entries
    from marvin.db.models.users.users import Users
    from marvin.services.group.group_purge import purge_group_dependents

    db_session.rollback()
    for model in (IntegrationRetryModel, IntegrationAlertModel, AutomationActionExecutionModel, AutomationExecutionModel):
        db_session.query(model).filter(model.group_id == ws.gid).delete()
    db_session.query(WorkspaceAutomationModel).filter(WorkspaceAutomationModel.group_id == ws.gid).delete()
    db_session.query(Entries).filter(Entries.group_id == ws.gid).delete()
    db_session.query(IntegrationModel).filter(IntegrationModel.group_id == ws.gid).delete()
    purge_group_dependents(db_session, ws.gid)
    db_session.query(Users).filter(Users.id == ws.uid).delete()
    db_session.query(Groups).filter(Groups.id == ws.gid).delete()
    db_session.commit()


@fixture
def ws(db_session):
    workspace = _workspace(db_session, "health")
    yield workspace
    app.dependency_overrides.pop(get_current_user, None)
    _purge(db_session, workspace)


@fixture
def other(db_session):
    workspace = _workspace(db_session, "other")
    yield workspace
    _purge(db_session, workspace)


# ── API ─────────────────────────────────────────────────────────────────────────


def _sign_in(ws, role: WorkspaceRole | None) -> TestClient:
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=ws.uid,
        group_id=ws.gid,
        active_group_id=ws.gid,
        admin=False,
        is_superuser=False,
        full_name="Ada Admin",
        email=f"{ws.slug}@t.test",
        platform_role=PlatformRole.NONE,
        workspace_memberships=[],
        get_workspace_role=lambda group_id: role if str(group_id) == str(ws.gid) else None,
    )
    return TestClient(app)
