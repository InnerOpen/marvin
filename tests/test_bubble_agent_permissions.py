"""The bubble's default Marvin (`POST /agent`) follows Marvin's permission matrix exactly as the Ask page does.

Both surfaces run the same agent, `marvin`; the bubble just reaches it through `/agent` while the Ask
page goes through `/agents/marvin/run`. These tests run both endpoints for the same caller, with the
real tool binding, and compare what the loop is handed.
"""

from dataclasses import replace

from marvin.services.ai import agents as agents_mod
from marvin.services.ai.agent import AgentResult, PendingCall
from marvin.services.ai.base import Message, ToolCall
from tests import _bubble_agent_permissions
from tests._bubble_agent_permissions import BLOCKED, MCP_READ, READ, _ask_page, _body, _bubble, _surface

ctl = _bubble_agent_permissions.ctl
ALLOWED_WRITE = "compose_entry"  # entries_author: Marvin allows (drafts are the soft gate)
ASK_FIRST = ("run_workflow", "mcp__srv__send", "mcp__srv__delete")  # automation_run / mcp / mcp_destructive


def _awaiting(tool: str):
    call = PendingCall(id="c1", tool=tool, arguments={})
    return AgentResult(
        answer="",
        steps=[],
        prompt_tokens=1,
        completion_tokens=1,
        total_tokens=2,
        stopped_reason="awaiting_approval",
        pending_calls=[call],
        convo=[
            Message(role="user", content="hi"),
            Message(role="assistant", content="", tool_calls=[ToolCall(id=call.id, name=call.tool, arguments={})]),
        ],
    )


def _block_in_marvins_matrix(monkeypatch, tool: str) -> None:
    marvin = agents_mod.SYSTEM_AGENTS["marvin"]
    monkeypatch.setitem(agents_mod.SYSTEM_AGENTS, "marvin", replace(marvin, tool_policy={tool: agents_mod.POLICY_BLOCK}))


# ── Parity with the Ask page ─────────────────────────────────────────────────


def test_bubble_marvin_binds_the_same_tools_as_the_ask_page_with_a_thread(ctl):
    assert _surface(_bubble(ctl)) == _surface(_ask_page(ctl))


def test_bubble_marvin_binds_the_same_tools_as_the_ask_page_without_a_thread(ctl):
    assert _surface(_bubble(ctl, thread_id=None)) == _surface(_ask_page(ctl, thread_id=None))


def test_bubble_marvin_drops_a_tool_marvins_matrix_blocks(ctl, monkeypatch):
    _block_in_marvins_matrix(monkeypatch, BLOCKED)
    assert BLOCKED not in _bubble(ctl) and BLOCKED not in _ask_page(ctl)


def test_bubble_marvin_flags_ask_first_tools_for_approval_when_it_has_a_thread(ctl):
    tools = _bubble(ctl)
    assert {name: tools[name].requires_approval for name in ASK_FIRST} == dict.fromkeys(ASK_FIRST, True)


def test_bubble_marvin_does_not_bind_ask_first_tools_without_a_thread(ctl):
    assert not set(ASK_FIRST) & set(_bubble(ctl, thread_id=None))


def test_bubble_marvin_keeps_reads_and_allowed_writes_unflagged(ctl):
    # Unchanged bubble behaviour: reads and Marvin's in-workspace writes run straight away.
    for thread_id in ("new", None):
        tools = _bubble(ctl, thread_id=thread_id)
        assert {name: tools[name].requires_approval for name in (READ, MCP_READ, ALLOWED_WRITE)} == {
            READ: False,
            MCP_READ: False,
            ALLOWED_WRITE: False,
        }


# ── Parking ──────────────────────────────────────────────────────────────────


def test_bubble_marvin_parks_an_ask_first_call_in_the_shape_the_bubble_handles(ctl):
    ctl.loop.results.append(_awaiting("run_workflow"))
    res = ctl.run_agent(_body("bubble", "new"))
    assert ctl.loop.tools[-1]["run_workflow"].requires_approval
    # capabilities.ts reads stoppedReason, threadId and pending[].tool to link to the Ask page.
    assert (res["stoppedReason"], res["pending"][0]["tool"], bool(res["threadId"])) == ("awaiting_approval", "run_workflow", True)
    assert ctl._thread_or_404(res["threadId"]).status == "awaiting_approval"


# ── GET /agent/tools: the bubble's tool list ─────────────────────────────────


def test_agent_tools_list_follows_marvins_matrix_and_marks_ask_first(ctl, monkeypatch):
    _block_in_marvins_matrix(monkeypatch, BLOCKED)
    listed = {t["name"]: t for t in ctl.list_agent_tools()}
    assert BLOCKED not in listed
    assert {name: listed[name]["asksFirst"] for name in ASK_FIRST} == dict.fromkeys(ASK_FIRST, True)
    assert {name: listed[name]["asksFirst"] for name in (READ, MCP_READ, ALLOWED_WRITE)} == dict.fromkeys((READ, MCP_READ, ALLOWED_WRITE), False)
    assert listed["mcp__srv__send"]["source"] == "external" and listed["mcp__srv__send"]["server"] == "Srv"
    # exactly what the bubble's run binds (with a thread to park on)
    assert {n: t["asksFirst"] for n, t in listed.items()} == _surface(_bubble(ctl))


# ── archive_entries: allowed by the matrix, asks per call ────────────────────


def test_marvin_binds_archive_entries_and_it_asks_only_per_published_call(ctl):
    """Marvin's matrix allows the entries_archive row (archive is reversible), so the tool is not "ask first"
    as a whole; its own check pends a call that would archive a published entry — only with a thread to park on."""
    for tools in (_bubble(ctl), _ask_page(ctl)):
        tool = tools["archive_entries"]
        assert (tool.category, tool.requires_approval, tool.approval_check is not None) == ("entries_archive", False, True)
    # no thread: still bound, but a published call is refused by the tool itself (no check to pend on)
    assert _bubble(ctl, thread_id=None)["archive_entries"].approval_check is None
