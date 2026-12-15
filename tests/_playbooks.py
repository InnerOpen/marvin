"""Fixtures and helpers that several test modules share, first written for ``test_playbooks``."""

import re
import uuid

import pytest

from marvin.db.models.users.roles import WorkspaceRole
from marvin.services.ai.base import AIProvider, CompletionResult, ToolCall
from tests import _content_role_gates as gates

workspace = gates.workspace  # fixture: a workspace with a signed-in user

BENCH = "bench-note-voice"
BENCH_DESCRIPTION = "How to write a Mash & Burn Bench Note. Use when drafting a bench note."
BENCH_BODY = "# Bench Note voice\n\nOpen with the bench. Two short paragraphs. Sign off with the batch number."


class FakeModel(AIProvider):
    """A scripted 'model': it reads the catalog in its system prompt, loads a Playbook whose name the request
    mentions, then looks something up with an everyday tool, then answers."""

    provider_type = "fake"
    display_name = "Fake"
    supports_tool_calls = True

    def __init__(self):
        self.systems: list[str] = []
        self.tool_names: list[set[str]] = []

    def complete_with_tools(self, messages, model, tools, options=None, tool_choice="auto"):
        self.systems.append(messages[0].content)
        self.tool_names.append({t["name"] if isinstance(t, dict) else t.name for t in tools})
        last = messages[-1]
        if last.role == "tool":
            called = [m for m in messages if m.role == "assistant" and m.tool_calls]
            used = [c.name for m in called for c in m.tool_calls]
            if used[-1] == "load_playbook":
                return _turn(tool_calls=[ToolCall(id="c2", name="find_entries", arguments={})])
            return _turn(content="Drafted following the Playbook.")
        asked = next(m for m in reversed(messages) if m.role == "user").content
        if forced := re.search(r"load playbook (\S+)", asked):  # a request that names one the catalog doesn't show
            return _turn(tool_calls=[ToolCall(id="c1", name="load_playbook", arguments={"name": forced.group(1)})])
        for name in re.findall(r"^- ([a-z0-9-]+):", messages[0].content, flags=re.M):
            if name in asked:
                return _turn(tool_calls=[ToolCall(id="c1", name="load_playbook", arguments={"name": name})])
        return _turn(content="Nothing special needed.")

    def complete(self, messages, model, options=None):  # pragma: no cover
        raise NotImplementedError

    def complete_structured(self, messages, model, output_schema, options=None):  # pragma: no cover
        raise NotImplementedError

    def list_models(self):  # pragma: no cover
        return []

    def test_connection(self):  # pragma: no cover
        return True, ""


def _turn(content="", tool_calls=None):
    return CompletionResult(content=content, prompt_tokens=5, completion_tokens=3, total_tokens=8, model="m", tool_calls=tool_calls or [])


def _playbook(db_session, gid, name=BENCH, *, description=BENCH_DESCRIPTION, body=BENCH_BODY, status="published"):
    from marvin.db.models.platform.entries import Entries
    from marvin.services.playbooks import ensure_playbook_type

    row = Entries(
        session=db_session,
        group_id=gid,
        entry_type_id=ensure_playbook_type(db_session, gid),
        title=name,
        slug=name,
        status=status,
        data_json={"name": name, "description": description, "body": body},
    )
    db_session.add(row)
    db_session.commit()
    return row


@pytest.fixture
def model(monkeypatch):
    """The workspace's AI provider, swapped for the scripted model."""
    from marvin.routes.ai.operations_controller import AIOperationsController

    fake = FakeModel()
    monkeypatch.setattr(AIOperationsController, "_agent_provider", lambda self: fake)
    monkeypatch.setattr(AIOperationsController, "_default_model", lambda self: "m")
    return fake


def _ask(workspace, message, role=WorkspaceRole.AUTHOR) -> dict:
    res = gates._sign_in(workspace, role).post("/api/ai/agent", json={"message": message, "source": "api"})
    assert res.status_code == 200, res.text
    return res.json()


def _tools_called(run) -> list[str]:
    return [s["tool"] for s in run["steps"]]


# ── The tools ────────────────────────────────────────────────────────────────


def _invoke(workspace, name, args, role=WorkspaceRole.VIEWER) -> dict:
    res = gates._sign_in(workspace, role).post(f"/api/ai/tools/{name}/invoke", json={"args": args})
    assert res.status_code == 200, res.text
    return res.json()


def _other_workspace(db_session):
    from marvin.db.models.groups import Groups

    slug = f"other-{uuid.uuid4().hex[:8]}"
    group = Groups(session=db_session, name=slug, slug=slug)
    db_session.add(group)
    db_session.commit()
    return group.id
