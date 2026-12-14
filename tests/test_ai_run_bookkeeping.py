"""Every AI path reads the same workspace settings and records what it spent.

Regressions: the tool, MCP and workflow paths resolved another model, ignored the logging policy and the output cap;
compose sent only the last image and left helper calls uncounted; revise said "applied" after a refused update.
"""

import uuid
from types import SimpleNamespace

from pytest import fixture


@fixture
def workspace(db_session):
    from marvin.db.models.groups import Groups
    from marvin.db.models.groups.ai_executions import AIExecutionModel
    from marvin.db.models.groups.ai_providers import AIModelModel, AIProviderModel
    from marvin.db.models.groups.ai_settings import WorkspaceAISettingsModel

    gid = uuid.uuid4()
    g = Groups(session=db_session, name=f"run-{gid.hex[:8]}", slug=f"run-{gid.hex[:8]}")
    g.id = gid
    db_session.add(g)
    db_session.commit()
    yield gid
    db_session.rollback()
    for model in (AIExecutionModel, AIModelModel, AIProviderModel, WorkspaceAISettingsModel):
        db_session.query(model).filter_by(group_id=gid).delete()
    db_session.query(Groups).filter_by(id=gid).delete()
    db_session.commit()


def test_the_default_model_comes_from_the_default_provider_row(db_session, workspace):
    from marvin.db.models.groups.ai_providers import AIModelModel, AIProviderModel
    from marvin.services.ai.factory import default_model

    provider = AIProviderModel(session=db_session, group_id=workspace, name="o", slug="o", provider_type="ollama", is_default=True)
    db_session.add(provider)
    db_session.flush()
    db_session.add(AIModelModel(session=db_session, provider_id=provider.id, group_id=workspace, name="m", model_id="llama-picked", is_default=True))
    db_session.commit()

    assert default_model(db_session, workspace) == "llama-picked"
