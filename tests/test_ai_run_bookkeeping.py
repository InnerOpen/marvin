"""Every AI path reads the same workspace settings and records what it spent.

Regressions: the tool, MCP and workflow paths resolved another model, ignored the logging policy and the output cap;
compose sent only the last image and left helper calls uncounted; revise said "applied" after a refused update.
"""

import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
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


# ── compose and revise ───────────────────────────────────────────────


class _Author:
    """A provider whose structured answers are queued by the test."""

    provider_type = "openai"
    supports_vision = True

    def __init__(self, *answers):
        self.answers = list(answers)
        self.messages = []

    def execute_operation(self, messages, model, schema, opts):
        self.messages.append(messages)
        return self.answers.pop(0), SimpleNamespace(prompt_tokens=10, completion_tokens=5, total_tokens=15)


@fixture
def note_type(db_session, workspace):
    from marvin.db.models.platform import Assets, Entries, EntryAssets, EntryTypes
    from marvin.db.models.users.users import Users

    schema = {"fields": [{"key": "body", "label": "Body", "type": "markdown"}, {"key": "due", "label": "Due", "type": "date"}]}
    et = EntryTypes(session=db_session, group_id=workspace, name="Note", slug="note", schema_json=schema)
    et.id = uuid.uuid4()
    db_session.add(et)
    db_session.commit()
    yield et
    db_session.rollback()
    ids = db_session.query(Entries.id).filter(Entries.group_id == workspace)
    db_session.query(EntryAssets).filter(EntryAssets.entry_id.in_(ids)).delete()
    db_session.query(Entries).filter(Entries.group_id == workspace).delete()
    db_session.execute(Assets.__table__.delete().where(Assets.group_id == workspace))
    db_session.query(EntryTypes).filter(EntryTypes.group_id == workspace).delete()
    db_session.execute(Users.__table__.delete().where(Users.group_id == workspace))
    db_session.commit()


def _uploader(db_session, gid):
    from marvin.db.models.users.users import Users

    uid = uuid.uuid4()
    name = f"u-{uid.hex[:8]}"
    db_session.execute(
        Users.__table__.insert().values(
            id=uid, group_id=gid, username=name, email=f"{name}@t.test", full_name="U", is_superuser=False, platform_role="NONE", auth_method="MARVIN"
        )
    )
    return uid


def _author(db_session, gid, provider):
    from marvin.services.ai.authoring import AuthoringService

    service = AuthoringService(db_session, gid, user=None, provider=provider, model="gpt-4o-mini")
    service._emit_entry_created = service._emit_entry_updated = lambda *a: None  # event rows are not under test
    return service


def test_compose_sends_every_attached_image_and_counts_the_alt_text_calls(db_session, workspace, note_type, monkeypatch):
    from marvin.db.models.groups.ai_executions import AIExecutionModel
    from marvin.db.models.platform import Assets
    from marvin.services.ai.base import ImagePart
    from marvin.services.ai.context import ContextBuilder

    def fake_images(self, limit=4):
        for asset in self._ctx.assets[:limit]:
            asset["image_data"] = asset["name"]
        return self

    monkeypatch.setattr(ContextBuilder, "with_asset_images", fake_images)
    ids = []
    for name in ("first", "second"):
        row = db_session.execute(
            Assets.__table__.insert().values(
                id=(aid := uuid.uuid4()),
                group_id=workspace,
                name=name,
                slug=name,
                original_filename=name,
                filename=name,
                extension="png",
                file_size=1,
                checksum="0",
                uploaded_by=_uploader(db_session, workspace),
                mime_type="image/png",
                asset_type="image",
                storage_key=name,
                storage_provider="local",
            )
        )
        assert row is not None
        ids.append(aid)
    note_type.recipe_json = {"enrichment": {"alt_text": True}}
    db_session.commit()

    provider = _Author({"title": "T"}, {"alt_text": "one"}, {"alt_text": "two"})
    service = _author(db_session, workspace, provider)
    attachments = service.recipe_asset_attachments(ids, note_type)
    out = service.compose(entry_type=note_type, brief="b", asset_ids=ids, asset_attachments=attachments, ground=False)

    sent = [p.data for p in provider.messages[0][-1].content if isinstance(p, ImagePart)]
    assert sent == ["first", "second"]
    row = db_session.get(AIExecutionModel, uuid.UUID(out["executionId"]))
    assert row.total_tokens == 15 * len(provider.messages) == 45


def test_revise_ignores_a_blank_for_an_unset_field(db_session, workspace, note_type):
    from marvin.db.models.platform import Entries

    _settings(db_session, workspace, approval_mode="allow-automatic-update")
    entry = Entries(session=db_session, group_id=workspace, entry_type_id=note_type.id, title="T", slug="t", data_json={"body": "old"})
    db_session.add(entry)
    db_session.commit()

    provider = _Author({"title": "T", "summary": "tighter", "body": "new", "due": ""})
    out = _author(db_session, workspace, provider).revise(entry=entry, instruction="tighten", ground=False)

    db_session.refresh(entry)
    assert (out["outcome"], entry.summary, entry.data_json) == ("applied", "tighter", {"body": "new"})


def test_revise_fails_when_the_update_is_refused(db_session, workspace, note_type):
    from marvin.db.models.groups.ai_executions import AIExecutionModel
    from marvin.db.models.platform import Entries

    _settings(db_session, workspace, approval_mode="allow-automatic-update")
    entry = Entries(session=db_session, group_id=workspace, entry_type_id=note_type.id, title="T", slug="t", data_json={})
    db_session.add(entry)
    db_session.commit()

    service = _author(db_session, workspace, _Author({"title": "T", "due": "next tuesday"}))
    with pytest.raises(HTTPException) as refused:
        service.revise(entry=entry, instruction="set the date", ground=False)

    assert refused.value.status_code == 400
    row = db_session.query(AIExecutionModel).filter_by(group_id=workspace).one()
    assert row.status == "failed"


def test_a_provider_that_cannot_be_built_is_an_error_not_an_unconfigured_workspace(monkeypatch):
    from unittest.mock import MagicMock

    from marvin.routes.ai.operations_controller import AIOperationsController
    from marvin.services.ai import factory

    def boom(*_):
        raise RuntimeError("secret backend unavailable")

    monkeypatch.setattr(factory, "get_workspace_ai_provider", boom)
    with pytest.raises(HTTPException) as err:
        AIOperationsController._configured_provider(MagicMock())
    assert err.value.status_code == 503

    def off(*_):
        raise factory.AIDisabledError("off")

    monkeypatch.setattr(factory, "get_workspace_ai_provider", off)
    assert AIOperationsController._configured_provider(MagicMock()) is None


def test_a_run_whose_session_broke_is_still_recorded_as_failed(db_session, workspace):
    """Recording a failure rolls back first. The operation runner used to commit straight into the broken transaction,
    which lost the failure and left the row "running"."""
    from marvin.db.models.groups import Groups
    from marvin.db.models.groups.ai_executions import AIExecutionModel
    from marvin.services.ai.operations import OperationContext
    from marvin.services.ai.operations.execute import OperationFailed, run_operation

    answer = SimpleNamespace(prompt_tokens=1, completion_tokens=1, total_tokens=2)
    provider = SimpleNamespace(provider_type="openai", execute_operation=lambda *a: ({"ok": True}, answer))
    operation = SimpleNamespace(slug="op", output_schema={}, build_prompt=lambda op_input, ctx: [])

    def refused_write(parsed):
        taken = db_session.get(Groups, workspace)
        db_session.add(Groups(session=db_session, name=taken.name, slug=taken.slug))
        db_session.flush()

    with pytest.raises(OperationFailed):
        run_operation(
            db_session,
            workspace,
            operation,
            op_input={},
            ctx=OperationContext(),
            provider=provider,
            model="m",
            source="api",
            finish=refused_write,
        )

    row = db_session.query(AIExecutionModel).filter_by(group_id=workspace).one()
    assert row.status == "failed" and row.duration_ms is not None and len(row.error_message) <= 2000
