# ruff: noqa: F811 — the `ws` fixture is imported, then named as a parameter
"""Fixtures and helpers that several test modules share, first written for ``test_workflow_agent_step``."""

import pytest

pytest.importorskip("marvin_integration_sdk", reason="integrations SDK not installed (optional feature)")

from marvin.db.models.groups.agents import WorkspaceAgentModel  # noqa: E402
from marvin.services.ai import factory  # noqa: E402
from marvin.services.ai.base import AIProvider, CompletionResult, ToolCall  # noqa: E402
from tests.test_workflow_library import ws  # noqa: F401, E402

DRAFT_ARGS = {"entry_type": "newsletter-issue", "title": "Launch post", "fields": {"body": "We shipped."}}


class Scripted(AIProvider):
    """A model that plays its turns in order (the last one repeats) and records what it was offered and told."""

    provider_type = "fake"
    display_name = "Fake"
    supports_tool_calls = True

    def __init__(self, *turns):
        self.turns = list(turns)
        self.systems: list[str] = []
        self.offered: list[set[str]] = []
        self.users: list[str] = []

    def complete_with_tools(self, messages, model, tools, options=None, tool_choice="auto"):
        self.systems.append(messages[0].content)
        self.users.append(next(m for m in reversed(messages) if m.role == "user").content)
        self.offered.append({t["name"] if isinstance(t, dict) else t.name for t in tools})
        return self.turns.pop(0) if len(self.turns) > 1 else self.turns[0]

    def complete(self, messages, model, options=None):  # pragma: no cover
        raise NotImplementedError

    def complete_structured(self, messages, model, output_schema, options=None):  # pragma: no cover
        raise NotImplementedError

    def list_models(self):  # pragma: no cover
        return []

    def test_connection(self):  # pragma: no cover
        return True, ""


def _turn(content="", *calls):
    tool_calls = [ToolCall(id=f"c{i}", name=name, arguments=args) for i, (name, args) in enumerate(calls)]
    return CompletionResult(content=content, prompt_tokens=10, completion_tokens=5, total_tokens=15, model="m", tool_calls=tool_calls)


@pytest.fixture
def model(monkeypatch):
    def use(*turns) -> Scripted:
        fake = Scripted(*turns)
        monkeypatch.setattr(factory, "get_workspace_ai_provider", lambda *a, **k: fake)
        return fake

    return use


def _agent(ws, slug="writer", **kw) -> WorkspaceAgentModel:
    fields = {"kind": "persona", "enabled": True, "allow_writes": True, "tool_policy": {"entries_author": "allow"}, **kw}
    ws.session.query(WorkspaceAgentModel).filter_by(group_id=ws.gid, slug=slug).delete()  # the fixture's own writer, replaced
    row = WorkspaceAgentModel(session=ws.session, group_id=ws.gid, slug=slug, name=slug.title(), **fields)
    ws.session.add(row)
    ws.session.commit()
    return row
