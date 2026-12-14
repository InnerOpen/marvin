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


def _settings(db_session, gid, **cols):
    from marvin.db.models.groups.ai_settings import WorkspaceAISettingsModel

    db_session.add(WorkspaceAISettingsModel(session=db_session, group_id=gid, **cols))
    db_session.commit()


def _crossings(monkeypatch) -> list:
    from marvin.services.ai import budget

    seen: list = []
    monkeypatch.setattr(budget, "emit_crossing", lambda group_id, crossing, **kw: seen.append(crossing))
    return seen


class _Completer:
    provider_type = "openai"

    def __init__(self):
        self.options = []

    def complete(self, messages, model, opts):
        self.options.append(opts)
        return SimpleNamespace(content="the answer", prompt_tokens=1_000_000, completion_tokens=1_000_000, total_tokens=2_000_000)


def test_an_unattended_run_follows_the_logging_policy_and_the_output_cap(db_session, workspace):
    from marvin.db.models.groups.ai_executions import AIExecutionModel
    from marvin.services.ai.agents import AgentSpec
    from marvin.services.ai.tools.base import ToolContext
    from marvin.services.ai.tools.builtins_agents import run_unattended

    _settings(db_session, workspace, logging_config={"log_inputs": False, "log_outputs": False}, budget_config={"max_tokens_per_request": 123})
    provider = _Completer()
    spec = AgentSpec(slug="m", name="M", kind="model", system_prompt="s")
    ctx = ToolContext(session=db_session, group_id=workspace, user=None, provider=provider)

    run = run_unattended(ctx, spec, "private words", role=1, model="gpt-4o-mini")

    row = db_session.query(AIExecutionModel).filter_by(group_id=workspace).one()
    assert run.answer == "the answer"
    assert (row.input_json, row.output_json) == (None, {"steps": 0})
    assert provider.options[0].max_tokens == 123


def test_a_tool_run_that_crosses_the_monthly_line_announces_it(db_session, workspace, monkeypatch):
    from marvin.services.ai.tools.base import ToolContext
    from marvin.services.ai.tools.builtins_agents import run_agent

    _settings(db_session, workspace, budget_config={"max_cost_per_month_usd": 0.01})
    seen = _crossings(monkeypatch)
    monkeypatch.setattr("marvin.services.ai.pricing.estimate_cost", lambda *a, **k: 1.0)
    monkeypatch.setattr("marvin.services.ai.factory.default_model", lambda session, gid: "gpt-4o-mini")
    ctx = ToolContext(session=db_session, group_id=workspace, user=None, provider=_Completer())
    ctx.user = SimpleNamespace(id=None, platform_role=None, get_workspace_role=lambda gid: None)
    monkeypatch.setattr("marvin.services.ai.tools.builtins_agents.caller_role", lambda ctx: 4)

    out = run_agent(ctx, {"agent": "chat", "message": "hi"})
    assert "executionId" in out, out

    assert [c.exceeded for c in seen] == [True]
