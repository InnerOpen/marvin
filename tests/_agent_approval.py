"""Fixtures and helpers that several test modules share, first written for ``test_agent_approval``."""

from marvin.services.ai.agent import AgentResult
from marvin.services.ai.base import Message, ToolCall


class _Bus:
    def __init__(self):
        self.events = []

    def dispatch(self, **kw):
        self.events.append(kw)

    def types(self):
        return [e["event_type"] for e in self.events]


class _Loop:
    """Scripted `run_agent_loop`: returns the next result; records every call's kwargs."""

    def __init__(self, *results):
        self.results = list(results)
        self.calls = []

    def __call__(
        self, provider, model, messages, tools, options=None, max_steps=6, on_event=None, resume=None, load_on_demand=False, tool_limit=None
    ):
        self.calls.append({"messages": messages, "tools": tools, "max_steps": max_steps, "resume": resume, "on_event": on_event})
        res = self.results.pop(0)
        if on_event:
            for ev in getattr(res, "_events", []):
                on_event(ev)
        return res


def _awaiting(*calls, steps=(), tokens=8):
    res = AgentResult(
        answer="",
        steps=list(steps),
        prompt_tokens=tokens - 3,
        completion_tokens=3,
        total_tokens=tokens,
        stopped_reason="awaiting_approval",
        pending_calls=list(calls),
        convo=[
            Message(role="user", content="tag it"),
            Message(role="assistant", content="", tool_calls=[ToolCall(id=c.id, name=c.tool, arguments=c.arguments) for c in calls]),
        ],
    )
    res._events = [{"type": "awaiting_approval", "calls": [{"id": c.id, "tool": c.tool} for c in calls]}]
    return res


def _done(answer="tagged", steps=(), tokens=10):
    return AgentResult(
        answer=answer, steps=list(steps), prompt_tokens=tokens - 4, completion_tokens=4, total_tokens=tokens, stopped_reason="complete"
    )
