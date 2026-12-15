"""Fixtures and helpers that several test modules share, first written for ``test_workflow_authoring``."""

import json
from types import SimpleNamespace

from marvin_integration_sdk import INTEGRATION_REGISTRY, IntegrationProvider, ProviderAction
from pytest import fixture

from marvin.db.models.groups.automations import WorkspaceAutomationModel
from marvin.db.models.users.roles import WorkspaceRole
from marvin.services.ai.tools import get_tool
from tests import _content_role_gates as gates

workspace = gates.workspace  # fixture: a workspace with a signed-in user (gates._sign_in)
P = gates.P
E, AD = WorkspaceRole.EDITOR, WorkspaceRole.ADMIN


class _Shop(IntegrationProvider):
    slug = "wf_author_shop"
    name = "Shop"
    actions = (
        ProviderAction(
            key="create_listing", label="Create listing", input_schema={"properties": {"title": {"type": "string"}}, "required": ["title"]}
        ),
        ProviderAction(key="refund", label="Refund", requires_approval=True),
    )


@fixture
def ws(db_session, workspace, monkeypatch):
    """The signed-in workspace with what a guide lists: an entry type, a collection, an integration, AI on."""
    from marvin.db.models.groups.ai_settings import WorkspaceAISettingsModel
    from marvin.db.models.groups.integrations import IntegrationModel
    from marvin.db.models.platform.collections import Collections
    from marvin.db.models.users.workspace_members import WorkspaceMembers

    monkeypatch.setitem(INTEGRATION_REGISTRY, _Shop.slug, _Shop())
    gid = workspace.gid
    # A real membership too: a workflow's steps run with its author's role, read from the database.
    db_session.add(WorkspaceMembers(session=db_session, user_id=workspace.uid, group_id=gid, workspace_role=AD))
    admin = gates._sign_in(workspace, AD)
    et = admin.post(f"{P}/entry-types", json={"name": "Recipe"}).json()
    db_session.add(Collections(session=db_session, group_id=gid, name="Featured", slug="featured"))
    db_session.add(IntegrationModel(session=db_session, group_id=gid, provider=_Shop.slug, name="Shop", slug="shop", enabled=True))
    db_session.add(WorkspaceAISettingsModel(session=db_session, group_id=gid, enabled=True, model="fake-model"))
    db_session.commit()
    yield SimpleNamespace(gid=gid, uid=workspace.uid, et=et, workspace=workspace, session=db_session)
    _cleanup(db_session, gid)


def _cleanup(session, gid):
    from marvin.db.models.groups.ai_executions import AIExecutionModel
    from marvin.db.models.groups.ai_threads import AIThreadModel
    from marvin.db.models.platform.entries import Entries
    from marvin.db.models.platform.entry_assets import EntryAssets
    from marvin.db.models.platform.scheduled_tasks import ScheduledTaskModel
    from marvin.db.models.users.workspace_members import WorkspaceMembers

    session.rollback()
    session.query(EntryAssets).filter(EntryAssets.entry_id.in_(session.query(Entries.id).filter(Entries.group_id == gid))).delete(
        synchronize_session=False
    )
    for model in (AIExecutionModel, AIThreadModel, ScheduledTaskModel, WorkspaceAutomationModel, Entries, WorkspaceMembers):
        session.query(model).filter(model.group_id == gid).delete(synchronize_session=False)
    session.commit()


def _ctx(ws, role=AD):
    member = SimpleNamespace(group_id=ws.gid, workspace_role=role)
    user = SimpleNamespace(id=ws.uid, admin=False, workspace_memberships=[member])
    return SimpleNamespace(session=ws.session, group_id=ws.gid, user=user, provider=None, logger=None)


def _tool(ws, name, args, role=AD) -> dict:
    return json.loads(get_tool(name).handler(_ctx(ws, role), args))


def _rows(ws):
    ws.session.expire_all()
    return ws.session.query(WorkspaceAutomationModel).filter_by(group_id=ws.gid).order_by(WorkspaceAutomationModel.name).all()
