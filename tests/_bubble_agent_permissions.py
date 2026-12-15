"""Fixtures and helpers that several test modules share, first written for ``test_bubble_agent_permissions``."""

import uuid
from types import SimpleNamespace

from pytest import fixture

from marvin.routes.ai import operations_controller as oc
from marvin.schemas.group.ai_execution import AIAgentRequest
from marvin.services.ai import agent as loop_mod
from marvin.services.ai.agent import AgentResult, AgentTool
from marvin.services.ai.operations.base import ROLE_ADMIN
from tests._users import member_of

READ = "search_content"  # entries_read: allow
MCP_READ = "mcp__srv__read"
BLOCKED = "attach_tag"  # Marvin's built-in matrix allows links; the test blocks it explicitly


class _Bus:
    def dispatch(self, **kw):
        pass


class _Loop:
    """Scripted `run_agent_loop`: records the tools each run is handed, returns the next result."""

    def __init__(self):
        self.results: list = []
        self.tools: list[dict[str, AgentTool]] = []

    def __call__(
        self, provider, model, messages, tools, options=None, max_steps=6, on_event=None, resume=None, load_on_demand=False, tool_limit=None
    ):
        self.tools.append({t.name: t for t in tools})
        return self.results.pop(0) if self.results else _done()


def _done():
    return AgentResult(answer="ok", steps=[], prompt_tokens=1, completion_tokens=1, total_tokens=2, stopped_reason="complete")


def _mcp_tools() -> list[AgentTool]:
    # Fresh objects per bind: `_restrict_tools` flags the ones it keeps as "ask first".
    def tool(name, category):
        return AgentTool(name=name, description=f"[Srv] {name}", input_schema={}, run=lambda a: "{}", category=category)

    return [tool(MCP_READ, "mcp_read"), tool("mcp__srv__send", "mcp"), tool("mcp__srv__delete", "mcp_destructive")]


@fixture
def ctl(db_session, monkeypatch):
    from marvin.db.models.groups import Groups

    gid = uuid.uuid4()
    g = Groups(session=db_session, name=f"bub-{gid.hex[:8]}", slug=f"bub-{gid.hex[:8]}")
    g.id = gid
    db_session.add(g)
    db_session.flush()
    monkeypatch.setattr(db_session, "commit", db_session.flush)

    c = oc.AIOperationsController.__new__(oc.AIOperationsController)
    c.session = db_session
    c.user = SimpleNamespace(id=uuid.uuid4(), admin=False, active_group_id=gid, group_id=gid, **member_of(gid))
    c._logger = None
    c.event_bus = _Bus()
    c.loop = _Loop()
    monkeypatch.setattr(oc.AIOperationsController, "group", property(lambda self: SimpleNamespace(name="ws")))
    monkeypatch.setattr(loop_mod, "run_agent_loop", c.loop)
    stubs = {
        "_user_role": lambda: ROLE_ADMIN,  # run_workflow (ADMIN) is among the tools under test
        "_agent_context_block": lambda t, i: None,
        "_bounded_history": lambda turns, max_turns: [],
        "_completion_opts": lambda: None,
        "_emit_budget_thresholds": lambda execution: None,
        "_maybe_emit_quota": lambda execution, error: None,
        "_check_budget": lambda: None,
        "_agent_provider": lambda: SimpleNamespace(provider_type="fake"),
        "_default_model": lambda: "m-default",
        "_require_tool_capable": lambda provider, model: None,
        "_resolve_entity_id": lambda t, i: None,
        "_external_mcp_tools": _mcp_tools,
        # Prompt wording is not under test here.
        "_persona": lambda: ("Marvin", ""),
        "_register_clause": lambda *a, **k: "",
        "_default_register": lambda *a, **k: "auto",
        "_effective_register": lambda *a, **k: "auto",
    }
    for name, fn in stubs.items():
        monkeypatch.setattr(c, name, fn, raising=False)
    yield c
    db_session.rollback()


def _body(source: str, thread_id: str | None) -> AIAgentRequest:
    return AIAgentRequest(message="hi", source=source, **({"threadId": thread_id} if thread_id else {}))


def _bubble(ctl, thread_id: str | None = "new") -> dict[str, AgentTool]:
    ctl.run_agent(_body("bubble", thread_id))
    return ctl.loop.tools[-1]


def _ask_page(ctl, thread_id: str | None = "new") -> dict[str, AgentTool]:
    ctl.run_named_agent("marvin", _body("ask_page", thread_id))
    return ctl.loop.tools[-1]


def _surface(tools: dict[str, AgentTool]) -> dict[str, bool]:
    """name → requires_approval: what the run may call, and which calls pause it."""
    return {name: bool(t.requires_approval) for name, t in tools.items()}
