"""A workspace's workflows, agents, forms, MCP servers and SMTP profiles survive an export and a restore."""

import uuid

from marvin.db.models.groups import Groups
from marvin.db.models.groups.agents import WorkspaceAgentModel
from marvin.db.models.groups.automations import WorkspaceAutomationModel
from marvin.db.models.groups.mcp_servers import WorkspaceMcpServerModel
from marvin.db.models.groups.smtp_profiles import WorkspaceSMTPProfileModel
from marvin.db.models.platform.forms import Forms
from marvin.repos.all_repositories import get_repositories
from marvin.repos.seed.workspace_exporter import WorkspaceExporter
from marvin.repos.seed.workspace_seed_loader import WorkspaceSeedLoader
from marvin.services.group.group_purge import purge_group_dependents

MODELS = (WorkspaceAgentModel, WorkspaceAutomationModel, WorkspaceMcpServerModel, WorkspaceSMTPProfileModel, Forms)

# What must come back, per section: the fields that say what each thing does and what it may do.
ROWS = {
    WorkspaceAgentModel: {
        "slug": "helper",
        "name": "Helper",
        "system_prompt": "Be brief.",
        "min_role": 3,
        "allow_writes": True,
        "tool_policy": {"search": "ask"},
        "enabled": True,
    },
    WorkspaceAutomationModel: {
        "slug": "notify",
        "name": "Notify",
        "enabled": True,
        "definition": {"trigger": {"type": "event", "event": "asset_uploaded"}, "actions": [{"kind": "entry", "op": "trash"}]},
    },
    WorkspaceMcpServerModel: {
        "slug": "tools",
        "name": "Tools",
        "transport": "http",
        "url": "https://tools.example.com/mcp",
        "secret_ref": "TOOLS_KEY",
        "allowed_tools": ["a"],
        "enabled": True,
    },
    WorkspaceSMTPProfileModel: {
        "name": "Mail",
        "host": "smtp.example.com",
        "port": 2525,
        "secret_ref": "MAIL_KEY",
        "auth_strategy": "SSL",
        "is_active": True,
    },
    Forms: {
        "slug": "contact",
        "name": "Contact",
        "status": "published",
        "schema_json": {"fields": [{"key": "email", "label": "Email", "type": "text"}]},
    },
}


def _workspace(db_session, label: str) -> Groups:
    tag = uuid.uuid4().hex[:8]
    group = Groups(session=db_session, name=f"{label}-{tag}", slug=f"{label}-{tag}")
    db_session.add(group)
    db_session.commit()
    return group


def test_definitions_survive_a_round_trip(db_session, tmp_path):
    source, target = _workspace(db_session, "rt-source"), _workspace(db_session, "rt-target")
    try:
        for model, values in ROWS.items():
            db_session.add(model(session=db_session, group_id=source.id, **values))
        db_session.commit()

        bundle = WorkspaceExporter(get_repositories(db_session, group_id=source.id)).export_workspace_bundle(temp_dir=tmp_path)
        WorkspaceSeedLoader(get_repositories(db_session, group_id=target.id)).load_seed_zip(bundle, target_group_id=str(target.id))

        db_session.expire_all()
        for model, values in ROWS.items():
            restored = db_session.query(model).filter(model.group_id == target.id).one()
            assert {key: getattr(restored, key) for key in values} == values, model.__name__
    finally:
        db_session.rollback()
        for group in (source, target):
            for model in MODELS:
                db_session.query(model).filter(model.group_id == group.id).delete()
            purge_group_dependents(db_session, group.id)
            db_session.query(Groups).filter(Groups.id == group.id).delete()
        db_session.commit()
