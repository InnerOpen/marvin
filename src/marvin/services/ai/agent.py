"""Server-side agent loop — iterative tool dispatch over the provider tool-calling API.

The loop is provider-agnostic: it drives `AIProvider.complete_with_tools` (Phase 2a) in a
read-eval cycle. Each turn the model either answers (loop ends) or requests tool calls; the loop
runs each tool, feeds the results back as role="tool" messages, and repeats until the model
answers or the step budget is exhausted.

Tools are supplied by the caller as `AgentTool`s — thin closures over Marvin's own capabilities
(search, browse, compose, run an operation). This keeps the loop generic and the tool wiring in
the controller, where it can reuse gating/repos.
"""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace

from marvin.core.root_logger import get_logger
from marvin.services.ai.base import AIProvider, CompletionOptions, Message, ToolDefinition
from marvin.services.ai.work_check import WorkCheck, with_unmet

logger = get_logger(__name__)

DEFAULT_MAX_STEPS = 6

# A reply that only *announces* a tool call ("give me a moment to check") ends the turn with nothing
# done — there is no later turn in a request/response loop. Ask the model once to do it now.
_DEFERRAL = re.compile(
    r"\b(give me a (moment|second|minute)|one (moment|second)|hold on|bear with me|"
    r"let me (check|look|search|find|fetch|pull|see|dig|have a look|take a look|get)|"
    r"i(?:'ll| will| am going to| shall)( just)? (check|look|search|find|fetch|pull|see|dig|get|scrape|gather))\b",
    re.IGNORECASE,
)
NUDGE = (
    "Do it now: call the tool in this turn instead of describing what you will do. There is no later "
    "turn — a reply that only promises to check is a failed reply."
)


# A reply can stop at the output allowance before any text: a thinking model (claude-sonnet-5-5 thinks first) may spend
# all of it thinking, which used to reach the person as a blank answer. Such a reply is asked for once more with this
# much room, tools off; if there is still no text, the person is told rather than shown nothing.
CUT_OFF = {"max_tokens", "length"}
ROOMY_MAX_TOKENS = 16000
EMPTY_ANSWER = "I ran out of room before I could write my answer. Ask again with a narrower request, for example a few entries at a time."
NO_ANSWER = "I didn't produce an answer that time. Please ask again."


def looks_like_deferral(text: str | None) -> bool:
    return bool(text) and _DEFERRAL.search(text) is not None


@dataclass
class AgentTool:
    """A capability the agent may call. `run` takes the decoded arguments and returns a string
    result (typically JSON) that is fed back to the model verbatim."""

    name: str
    description: str
    input_schema: dict
    run: Callable[[dict], str]
    category: str = ""  # permission-matrix row, see tools/categories.py
    # "Ask first": the loop does not run this tool — it pends the call for the user's decision and
    # the run resumes (approved → run; denied → the model is told) via ResumeState.
    requires_approval: bool = False
    # Per call: a preview dict when *this* call must be approved whatever the policy (a big bulk
    # write, see tools/bulk_writes.py), else None. Set only on runs that can park.
    approval_check: Callable[[dict], dict | None] | None = None


@dataclass
class AgentStep:
    """One tool invocation in the trace, for the response and audit."""

    tool: str
    arguments: dict
    result: str


PENDING_CALL = "call"
PENDING_HANDOFF = "handoff"


@dataclass
class PendingCall:
    """A tool call the run is waiting on.

    `kind="call"`: an "ask first" call waiting for the user's decision. `kind="handoff"`: a tool that
    deferred (`ToolDeferred`) — a hand-off whose specialist parked on its own ask; nobody decides it
    directly, its output arrives through `ResumeState.outputs` once the specialist finishes. `child`
    is the deferring tool's record (for a hand-off: the specialist and its own pending calls).
    """

    id: str
    tool: str
    arguments: dict
    # What the approval card shows beyond the arguments (a bulk write's targets × items), if any.
    preview: dict | None = None
    kind: str = PENDING_CALL
    child: dict | None = None


class ToolDeferred(Exception):  # noqa: N818 — a control-flow signal, not an error
    """Raised by a tool whose result is not ready yet: a hand-off whose specialist parked for the
    user's approval. The loop pends the call (`kind="handoff"`, with `child`) instead of failing it;
    the result is fed in on resume via `ResumeState.outputs`."""

    def __init__(self, child: dict):
        super().__init__("tool deferred")
        self.child = child


@dataclass
class AgentResult:
    answer: str
    steps: list[AgentStep] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cached_prompt_tokens: int = 0  # of prompt_tokens, served from the provider's prompt cache (summed over the calls)
    cache_write_tokens: int = 0
    stopped_reason: str = "complete"  # "complete" | "max_steps" | "awaiting_approval"
    # Set when stopped_reason == "awaiting_approval": what is waiting, and the transcript to resume from.
    pending_calls: list[PendingCall] = field(default_factory=list)
    convo: list[Message] = field(default_factory=list)
    # Set when the run had a work check (`run_agent_loop(work_check=…)`): what it checked and what is still unmet.
    check: dict | None = None


@dataclass
class ResumeState:
    """Continue a paused run: its transcript, the calls that were pending, and the user's decisions."""

    convo: list[Message]
    pending: list[PendingCall]
    decisions: dict[str, str]  # call id → "approve" | "deny" (missing = deny)
    # Deferred (hand-off) calls whose result is now known: call id → the tool output. A hand-off call
    # missing here is still waiting (its specialist parked again) and stays pending.
    outputs: dict[str, str] = field(default_factory=dict)


DECISION_APPROVE = "approve"
DECISION_DENY = "deny"
STOPPED_AWAITING_APPROVAL = "awaiting_approval"
DECLINED_RESULT = json.dumps({"error": "the user declined this action; do not retry it, continue without it"})
# An approved call whose tool is no longer bound when the run resumes (the caller's role or the agent's
# matrix changed while it waited): never run with wider rights than the decision-time binding.
NOT_PERMITTED_RESULT = json.dumps({"error": "this action is no longer permitted for you; do not retry it, continue without it"})


# ── Parking a paused run: the pending calls and the steps so far as JSON ────────────────────────


def serialize_pending(calls: list[PendingCall]) -> list[dict]:
    out = []
    for c in calls:
        d = {"id": c.id, "tool": c.tool, "arguments": dict(c.arguments or {})}
        if c.preview:
            d["preview"] = dict(c.preview)
        if c.kind != PENDING_CALL:
            d["kind"] = c.kind
        if c.child is not None:
            d["child"] = dict(c.child)
        out.append(d)
    return out


def deserialize_pending(data) -> list[PendingCall]:
    out: list[PendingCall] = []
    for d in data or []:
        if not isinstance(d, dict) or not d.get("id") or not d.get("tool"):
            continue
        preview = d.get("preview") if isinstance(d.get("preview"), dict) else None
        child = d.get("child") if isinstance(d.get("child"), dict) else None
        out.append(
            PendingCall(
                id=str(d["id"]),
                tool=str(d["tool"]),
                arguments=dict(d.get("arguments") or {}),
                preview=preview,
                kind=str(d.get("kind") or PENDING_CALL),
                child=child,
            )
        )
    return out


# Decidable ids of a nested park are paths: the parent's hand-off call id, "/", the child's call id
# (and so on down, when hand-offs nest).
PATH_SEP = "/"


def flatten_pending(calls, prefix: str = "", chain: tuple = ()) -> list[dict]:
    """One flat list of what the user decides, from a (possibly nested) serialized pending record.

    A plain call keeps its shape (and gains `via` when it belongs to a specialist); a hand-off call is
    replaced by its specialist's own pending calls, ids prefixed with the hand-off's id — `c1/c7` —
    each tagged `via` (the specialist's slug), `viaName`, `viaChain` (outermost first),
    `childThreadId` and `childExecutionId`. The parent's own asks come first, in call order.
    """
    out: list[dict] = []
    for c in calls or []:
        if not isinstance(c, dict) or not c.get("id"):
            continue
        cid = f"{prefix}{c['id']}"
        child = c.get("child") if isinstance(c.get("child"), dict) else None
        if c.get("kind") == PENDING_HANDOFF and child is not None:
            agent = str(child.get("agent") or "")
            link = {
                "agent": agent,
                "name": child.get("name") or agent,
                "thread_id": child.get("thread_id"),
                "execution_id": child.get("execution_id"),
            }
            sub = (*chain, link)
            out.extend(flatten_pending(child.get("calls"), prefix=f"{cid}{PATH_SEP}", chain=sub))
            continue
        item = {k: v for k, v in c.items() if k not in ("kind", "child")}
        item["id"] = cid
        if chain:
            item["via"] = chain[-1]["agent"]
            item["viaName"] = chain[-1]["name"]
            item["viaChain"] = [link["agent"] for link in chain]
            if chain[-1].get("thread_id"):
                item["childThreadId"] = str(chain[-1]["thread_id"])
            if chain[-1].get("execution_id"):
                item["childExecutionId"] = str(chain[-1]["execution_id"])
        out.append(item)
    return out


def split_decisions(decisions: dict[str, str], call_id: str) -> dict[str, str]:
    """The part of a path-keyed decision map that belongs under hand-off call `call_id`, ids relative to it."""
    head = f"{call_id}{PATH_SEP}"
    return {k[len(head) :]: v for k, v in (decisions or {}).items() if k.startswith(head)}


def serialize_steps(steps: list[AgentStep]) -> list[dict]:
    """Untruncated — these are replayed into the resumed run's own trace, not shown to the user yet."""
    return [{"tool": s.tool, "arguments": dict(s.arguments or {}), "result": s.result} for s in steps]


def deserialize_steps(data) -> list[AgentStep]:
    out: list[AgentStep] = []
    for d in data or []:
        if not isinstance(d, dict) or not d.get("tool"):
            continue
        out.append(AgentStep(tool=str(d["tool"]), arguments=dict(d.get("arguments") or {}), result=str(d.get("result") or "")))
    return out


EventListener = Callable[[dict], None]


def _notify(on_event: EventListener | None, event: dict) -> None:
    """Tell the listener; a listener that raises must never kill the run."""
    if on_event is None:
        return
    try:
        on_event(event)
    except Exception:  # noqa: BLE001 — progress reporting is best-effort
        pass


def _approval_needed(tool: AgentTool | None, arguments: dict) -> tuple[bool, dict | None]:
    """(pend?, preview) for one call: an "ask first" tool always pends; any tool pends a call its
    `approval_check` flags. A check that raises fails closed: the call pends with a "could not check" card
    (and the cause is logged) rather than running unchecked. Bad input never reaches here: `bind` handles it."""
    if tool is None:
        return False, None
    preview = None
    if tool.approval_check is not None:
        try:
            preview = tool.approval_check(arguments)
        except Exception:  # noqa: BLE001 — a check that cannot decide asks first
            from marvin.services.ai.tools.bulk_writes import check_failed_preview

            logger.warning("approval check for %s raised; pending the call for approval", tool.name, exc_info=True)
            preview = check_failed_preview(tool.name)
    return (tool.requires_approval or preview is not None), preview


def _event_calls(pending: list[PendingCall]) -> list[dict]:
    """The `awaiting_approval` event's calls: what the user decides, hand-offs flattened to their specialist's asks."""
    return [
        {"id": c["id"], "tool": c["tool"], **({"via": c["via"]} if c.get("via") else {})}
        for c in flatten_pending(serialize_pending(pending))
        if c.get("tool")
    ]


# ── Tools on demand ──────────────────────────────────────────────────────────
# An agent bound to every tool its role allows sends ~50 tool definitions with each question — most of the prompt.
# It keeps the everyday ones loaded (CORE_CATEGORIES) and gets `load_tools` for the rest, by category; a call to an
# unloaded tool by name loads its category first, so its approval rules apply before it runs.
CORE_CATEGORIES = frozenset({"entries_read", "entries_author", "library_read", "docs_read", "playbooks_read", "agents_read", "agents_run"})
LOAD_TOOLS = "load_tools"


def split_on_demand(tools: list[AgentTool]) -> tuple[list[AgentTool], dict[str, list[AgentTool]]]:
    """(the tools to load now, {category: tools to load on demand}). A tool with no category stays loaded."""
    core, rest = [], {}
    for t in tools:
        if not t.category or t.category in CORE_CATEGORIES:
            core.append(t)
        else:
            rest.setdefault(t.category, []).append(t)
    return core, rest


def _loader_tool(on_demand: dict[str, list[AgentTool]], activate: Callable[[list[str]], list[str]]) -> AgentTool:
    from marvin.services.ai.tools.categories import CATEGORY_BY_ID

    def label(cat: str) -> str:
        c = CATEGORY_BY_ID.get(cat)
        names = ", ".join(t.name for t in on_demand[cat])
        return f"- {cat}: {c.description if c else cat} ({names})"

    groups = "\n".join(label(c) for c in sorted(on_demand))
    return AgentTool(
        name=LOAD_TOOLS,
        description=(
            "Load more of your tools for this conversation. You start with reading, searching and drafting tools; "
            "load a group when the request needs it, then call its tools on your next step. Groups:\n" + groups
        ),
        input_schema={
            "type": "object",
            "properties": {"categories": {"type": "array", "items": {"type": "string", "enum": sorted(on_demand)}, "minItems": 1}},
            "required": ["categories"],
        },
        run=lambda args: json.dumps({"loaded": activate(list(args.get("categories") or []))}),
        category="",
    )


class _Toolset:
    """The run's tools, growing as on-demand categories are loaded. `defs` and `by_name` are updated in place, so the
    loop's references stay current."""

    def __init__(self, tools: list[AgentTool], on_demand: dict[str, list[AgentTool]] | None, on_event: EventListener | None):
        self.on_event = on_event
        self.tools = list(tools)
        self.waiting = {cat: list(group) for cat, group in (on_demand or {}).items() if group}
        self.category_of = {t.name: cat for cat, group in self.waiting.items() for t in group}
        if self.waiting:
            self.tools.append(_loader_tool(self.waiting, self.activate))
        self.by_name = {t.name: t for t in self.tools}
        self.defs: list[ToolDefinition] = []
        self._rebuild()

    def _rebuild(self) -> None:
        self.defs[:] = [ToolDefinition(name=t.name, description=t.description, input_schema=t.input_schema) for t in self.tools]

    def activate(self, categories: list[str]) -> list[str]:
        """Load these on-demand categories into the run; the tool names now added."""
        added = []
        for cat in categories:
            for t in self.waiting.pop(cat, []):
                if t.name not in self.by_name:
                    self.tools.append(t)
                    self.by_name[t.name] = t
                    added.append(t.name)
        self._rebuild()
        if added:
            _notify(self.on_event, {"type": "tools_loaded", "categories": categories, "tools": added})
        return added

    def _refuser(self, convo, tool_limit):
        """The run's tool limit now (see `run_agent_loop`): None, or a function from a tool name to its refusal."""
        return tool_limit(convo, set(self.by_name) | set(self.category_of)) if tool_limit else None

    def offered(self, convo, tool_limit) -> list[ToolDefinition]:
        """The tool definitions to show the model: all of them, less those the limit refuses."""
        refuse = self._refuser(convo, tool_limit)
        return self.defs if refuse is None else [d for d in self.defs if refuse(d.name) is None]

    def refusal(self, name: str, convo, tool_limit) -> str | None:
        """Why a call to a bound tool may not run under the limit, or None."""
        refuse = self._refuser(convo, tool_limit)
        return refuse(name) if refuse is not None and name in self.by_name else None

    def ensure_loaded(self, name: str) -> None:
        """A call to a tool still waiting on demand loads its category first, so its approval rules apply."""
        cat = self.category_of.get(name)
        if name not in self.by_name and cat in self.waiting:
            self.activate([cat])


def _answer_of(completion, provider: AIProvider, convo: list[Message], model: str, tool_defs, options, account) -> str:
    """The completion's text, asking once more with more room when it was cut off before any (see CUT_OFF)."""
    if (completion.content or "").strip():
        return completion.content
    if completion.stop_reason not in CUT_OFF:
        return NO_ANSWER
    if options is None or (options.max_tokens or 0) < ROOMY_MAX_TOKENS:
        roomy = replace(options, max_tokens=ROOMY_MAX_TOKENS) if options is not None else CompletionOptions(max_tokens=ROOMY_MAX_TOKENS)
        try:
            again = provider.complete_with_tools(convo, model, tool_defs, roomy, tool_choice="none")
        except Exception:  # a model whose output limit is below ROOMY_MAX_TOKENS refuses the request
            again = None
        if again is not None:
            account(again)
            if (again.content or "").strip():
                return again.content
    return EMPTY_ANSWER


def _send_back(completion, convo, has_tools: bool, state: dict, work_check: WorkCheck | None, steps_left: int) -> str | None:
    """When the model stops calling tools: the message that sends it back to work (a stall it announced but didn't do —
    once; then the work check, while a step is left), or None to let it answer."""
    if has_tools and not state["nudged"] and looks_like_deferral(completion.content):
        state["nudged"] = True
        return NUDGE
    if work_check is not None and steps_left > 0:
        return work_check.follow_up(convo)
    return None


def _finished(result: AgentResult, answer: str, work_check: WorkCheck | None, convo) -> AgentResult:
    """Close a run with its answer; with a work check, record what it checked and list what is still unmet."""
    result.answer = answer
    if work_check is not None:
        result.check = work_check.summary(convo)
        result.answer = with_unmet(result.answer, result.check)
    return result


def run_agent_loop(
    provider: AIProvider,
    model: str,
    messages: list[Message],
    tools: list[AgentTool],
    options: CompletionOptions | None = None,
    max_steps: int = DEFAULT_MAX_STEPS,
    on_event: EventListener | None = None,
    resume: ResumeState | None = None,
    load_on_demand: bool = False,
    tool_limit: Callable[[list[Message], set[str]], Callable[[str], str | None] | None] | None = None,
    work_check: WorkCheck | None = None,
) -> AgentResult:
    """Drive the tool-calling loop and return the final answer plus the tool-call trace.

    `on_event` (optional) hears the run as it happens: `{"type": "thinking"}` before each model
    call, `{"type": "tool_call", "tool", "arguments"}` / `{"type": "tool_result", "tool", "ok"}`
    around each tool — the feed behind a live step timeline.

    Tools flagged `requires_approval`, and calls a tool's `approval_check` flags, are not run: within one completion the other calls run as
    usual and the flagged ones pend; the loop returns with `stopped_reason="awaiting_approval"`,
    `pending_calls` and the transcript (`convo`). Call again with `resume` (the transcript, the
    pending calls and the user's decisions) and a fresh step budget: approved calls run, denied
    ones answer the model with a decline, and the loop continues. Every provider needs one tool
    message per call id, so the transcript is only ever handed back complete.

    A tool may also defer (`ToolDeferred` — a hand-off whose specialist parked on its own ask): the
    call pends as `kind="handoff"` beside the batch's other calls, which still run. On resume its
    output comes from `resume.outputs`; while it is missing (the specialist parked again) the loop
    settles what it can — approved calls run, denied ones are declined — and parks again without
    asking the model.

    `tool_limit` narrows what the run may call while something (a loaded Playbook) says so. It is asked before each
    model call and each tool call with the transcript so far and the names of every tool the run has, and returns None
    (no limit) or a function from a tool name to a refusal (a JSON string the model gets instead of the tool's result)
    or None when the tool may run. It only removes: a tool the run was not bound to stays unknown.

    `work_check` (optional, off by default) checks the run's work when the model stops calling tools: gaps Marvin sees
    in the transcript and the "Done when" checklist of the Playbooks in effect go back to the model, and the loop carries
    on — at most `MAX_GATE_ROUNDS` times, and only while a step is left (services/ai/work_check.py). The result's `check`
    records what was checked and what is unmet; unmet gaps are listed under the answer. Without it, nothing changes.
    """
    # load_on_demand: start with CORE_CATEGORIES and let the model load the rest (split_on_demand, `load_tools`).
    loaded, on_demand = split_on_demand(tools) if load_on_demand else (tools, None)
    toolset = _Toolset(loaded, on_demand, on_event)
    tools, tool_defs, by_name, ensure_loaded = toolset.tools, toolset.defs, toolset.by_name, toolset.ensure_loaded
    result = AgentResult(answer="")
    convo: list[Message] = list(resume.convo) if resume is not None else list(messages)
    stop_state = {"nudged": False}

    def account(completion) -> None:
        result.prompt_tokens += completion.prompt_tokens or 0
        result.completion_tokens += completion.completion_tokens or 0
        result.total_tokens += completion.total_tokens or 0
        result.cached_prompt_tokens += getattr(completion, "cached_prompt_tokens", 0) or 0
        result.cache_write_tokens += getattr(completion, "cache_write_tokens", 0) or 0

    def record(call_id: str, name: str, arguments: dict, out: str) -> None:
        result.steps.append(AgentStep(tool=name, arguments=arguments, result=out))
        convo.append(Message(role="tool", content=out, tool_call_id=call_id))

    def limit_refusal(name: str) -> str | None:
        return toolset.refusal(name, convo, tool_limit)

    def dispatch(call_id: str, name: str, arguments: dict, deferred: list[PendingCall]) -> None:
        tool = by_name.get(name)
        _notify(on_event, {"type": "tool_call", "tool": name, "arguments": arguments})
        ok = True
        if (refusal := limit_refusal(name)) is not None:
            ok = False
            out = refusal
        elif tool is None:
            ok = False
            out = json.dumps({"error": f"unknown tool: {name}"})
        else:
            try:
                out = tool.run(arguments)
            except ToolDeferred as d:
                # No tool message yet: the call stays open until its result is fed in on resume.
                _notify(on_event, {"type": "tool_result", "tool": name, "ok": True, "deferred": True})
                deferred.append(PendingCall(id=call_id, tool=name, arguments=arguments, kind=PENDING_HANDOFF, child=d.child))
                return
            except Exception as e:  # tool failures are surfaced to the model, not fatal
                ok = False
                out = json.dumps({"error": str(e)})
        _notify(on_event, {"type": "tool_result", "tool": name, "ok": ok})
        record(call_id, name, arguments, out)

    def stop_awaiting(pending: list[PendingCall]) -> AgentResult:
        _notify(on_event, {"type": "awaiting_approval", "calls": _event_calls(pending)})
        result.pending_calls = pending
        result.convo = convo
        result.stopped_reason = STOPPED_AWAITING_APPROVAL
        return result

    if resume is not None:
        still: list[PendingCall] = []
        for call in resume.pending:
            arguments = dict(call.arguments or {})
            ensure_loaded(call.tool)  # a paused call to a tool loaded on demand: load it again for the resume
            if call.kind == PENDING_HANDOFF:
                if call.id in resume.outputs:
                    _notify(on_event, {"type": "tool_result", "tool": call.tool, "ok": True})
                    record(call.id, call.tool, arguments, resume.outputs[call.id])
                else:
                    still.append(call)  # the specialist is still waiting on the user
            elif resume.decisions.get(call.id) != DECISION_APPROVE:
                _notify(on_event, {"type": "declined", "tool": call.tool})
                convo.append(Message(role="tool", content=DECLINED_RESULT, tool_call_id=call.id))
            elif call.tool not in by_name:
                _notify(on_event, {"type": "declined", "tool": call.tool, "reason": "not_permitted"})
                record(call.id, call.tool, arguments, NOT_PERMITTED_RESULT)
            else:
                dispatch(call.id, call.tool, arguments, still)
        if still:
            # Something is still out (a specialist re-parked, or an approved hand-off parked): wait again
            # without asking the model — the transcript only goes back to it complete.
            return stop_awaiting(still)

    for _step in range(max_steps):
        _notify(on_event, {"type": "thinking"})
        completion = provider.complete_with_tools(convo, model, toolset.offered(convo, tool_limit), options)
        account(completion)

        if not completion.tool_calls:
            if (sent_back := _send_back(completion, convo, bool(tools), stop_state, work_check, max_steps - 1 - _step)) is not None:
                convo.append(Message(role="assistant", content=completion.content or ""))
                convo.append(Message(role="user", content=sent_back))
                continue
            return _finished(result, _answer_of(completion, provider, convo, model, tool_defs, options, account), work_check, convo)

        convo.append(Message(role="assistant", content=completion.content or "", tool_calls=completion.tool_calls))
        pending: list[PendingCall] = []
        deferred: list[PendingCall] = []
        for call in completion.tool_calls:
            arguments = dict(call.arguments or {})
            ensure_loaded(call.name)
            if limit_refusal(call.name) is not None:  # refused before any ask-first: nothing to approve
                dispatch(call.id, call.name, arguments, deferred)
                continue
            pend, preview = _approval_needed(by_name.get(call.name), arguments)
            if pend:
                pending.append(PendingCall(id=call.id, tool=call.name, arguments=arguments, preview=preview))
                continue
            dispatch(call.id, call.name, arguments, deferred)
        if pending or deferred:
            return stop_awaiting(pending + deferred)

    # Step budget exhausted: force a final answer with tools disabled (keeps the tool history valid).
    convo.append(Message(role="user", content="You have used your tool budget. Give your best final answer now, using what you've gathered."))
    _notify(on_event, {"type": "thinking"})
    final = provider.complete_with_tools(convo, model, tool_defs, options, tool_choice="none")
    account(final)
    result.stopped_reason = "max_steps"
    return _finished(result, _answer_of(final, provider, convo, model, tool_defs, options, account), work_check, convo)
