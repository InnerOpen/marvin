"""A restored definition is validated like a save: an invalid one comes back switched off and is counted."""

import json

from marvin.db.models.groups.agents import WorkspaceAgentModel
from marvin.db.models.groups.automations import WorkspaceAutomationModel
from marvin.db.models.groups.webhooks import GroupWebhooksModel
from marvin.repos.all_repositories import get_repositories
from marvin.repos.seed.workspace_seed_loader import WorkspaceSeedLoader
from marvin.schemas.group import webhook as webhook_schema
from tests.signed_in import team  # noqa: F401 — fixture


def test_invalid_definitions_are_restored_switched_off(db_session, team, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(webhook_schema, "private_destinations_blocked", lambda: True)  # as in production
    bundle = tmp_path / "bundle.json"
    bundle.write_text(
        json.dumps(
            {
                "agents": [{"slug": "helper", "name": "Helper", "minRole": 99, "allowWrites": True, "toolPolicy": {"x": "always"}}],
                "automations": [{"slug": "broken", "name": "Broken", "enabled": True, "definition": {"trigger": 7}}],
                "webhooks": [
                    {"url": "http://127.0.0.1/hook", "name": "Internal", "enabled": True},
                    {"url": "not a url", "name": "Bad", "enabled": True},
                ],
            }
        )
    )
    try:
        results = WorkspaceSeedLoader(get_repositories(db_session, group_id=team.gid)).load_seed_file(bundle, target_group_id=str(team.gid))

        assert results["errors"] == 4
        agent = db_session.query(WorkspaceAgentModel).filter_by(group_id=team.gid).one()
        assert (agent.enabled, agent.allow_writes, agent.min_role, agent.tool_policy) == (False, False, 5, None)
        assert db_session.query(WorkspaceAutomationModel).filter_by(group_id=team.gid).one().enabled is False
        assert db_session.query(GroupWebhooksModel).filter_by(group_id=team.gid).one().enabled is False
    finally:
        db_session.rollback()
        for model in (WorkspaceAgentModel, WorkspaceAutomationModel, GroupWebhooksModel):
            db_session.query(model).filter(model.group_id == team.gid).delete()
        db_session.commit()
