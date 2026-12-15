"""What is recorded when a run finishes, pauses or fails."""

from fastapi import HTTPException

from marvin.schemas.group.ai_execution import AIAgentRequest
from marvin.services.ai.executions import logging_policy, record_failure
from marvin.services.ai.parked_runs import EXECUTION_STATUS_AWAITING


def _with_run_trace(metadata: dict | None, steps) -> dict:
    """A run's metadata plus what its trace shows it did, kept whatever the output-logging policy:
    `tools`, the names of the tools it used in first-use order — what the AI Executions list says the run did
    ("used draft workflow, find entries") — and `playbooks`, the Playbooks it loaded (`{id, name}`; absent when none)."""
    from marvin.services.playbooks import USED_KEY, playbooks_used

    names: list[str] = []
    for step in steps:
        tool = getattr(step, "tool", None)
        if tool and tool not in names:
            names.append(tool)
    trace = {**(metadata or {}), "tools": names}
    if used := playbooks_used(steps):
        trace[USED_KEY] = used
    return trace


class RunBookkeeping:
    """The execution record and live progress of a run: finished, paused for approval, or failed."""

    # ── Agent helpers ──────────────────────────────────────────────────

    def _start_progress(self, body: AIAgentRequest, thread=None, execution=None):
        """(run_id, on_event) for a run the client wants to watch, or (None, None).

        The run's thread and execution are recorded with it, so a client that lost the response
        (navigated away mid-run) can still find the answer.
        """
        from marvin.services.ai import run_progress

        run_id = run_progress.normalize_run_id(body.client_run_id)
        if run_id is None:
            return None, None
        run_progress.start(
            run_id,
            (self.group_id, self.user.id),
            thread_id=thread.id if thread is not None else None,
            execution_id=execution.id if execution is not None else None,
        )
        return run_id, lambda event: run_progress.push(run_id, event)

    @staticmethod
    def _finish_progress(run_id: str | None, status_: str, error: str | None = None) -> None:
        from marvin.services.ai import run_progress

        if run_id is not None:
            run_progress.finish(run_id, status_, error)

    @staticmethod
    def _http_error_text(e: HTTPException) -> str:
        import json

        return e.detail if isinstance(e.detail, str) else json.dumps(e.detail)

    def _account_execution(self, execution, result, provider, model, start: float) -> None:
        """Add a loop leg's tokens and wall time to the execution row (a resumed run keeps its row)."""
        import time

        from marvin.services.ai.pricing import cost_of

        execution.prompt_tokens = int(execution.prompt_tokens or 0) + int(result.prompt_tokens or 0)
        execution.completion_tokens = int(execution.completion_tokens or 0) + int(result.completion_tokens or 0)
        execution.total_tokens = int(execution.total_tokens or 0) + int(result.total_tokens or 0)
        execution.cached_prompt_tokens = int(execution.cached_prompt_tokens or 0) + int(getattr(result, "cached_prompt_tokens", 0) or 0)
        execution.cache_write_tokens = int(execution.cache_write_tokens or 0) + int(getattr(result, "cache_write_tokens", 0) or 0)
        execution.duration_ms = int(execution.duration_ms or 0) + int((time.monotonic() - start) * 1000)
        execution.estimated_cost_usd = cost_of(provider.provider_type, model, execution)

    def _finish_agent_run(
        self,
        *,
        provider,
        model,
        body: AIAgentRequest,
        thread,
        execution,
        result,
        steps: list,
        referrals: list[dict],
        agent_slug: str,
        start: float,
        run_id,
        log_outputs: bool,
        parent_thread_id=None,
        record_user: bool = True,
        mood=None,
    ) -> dict:
        """The tail of a run that answered: close the execution, store the turn(s), emit, respond.

        `steps` is the whole trace — on a resumed run the steps from before the park plus the new
        ones — and drives the output, sources, hand-offs and the stored turn. Tokens and duration
        accumulate on the execution row.
        """
        from datetime import UTC, datetime

        from marvin.services.ai.threads import extract_handoffs, extract_sources
        from marvin.services.playbooks.memory import in_effect as playbooks_in_effect

        execution.status = "completed"
        execution.completed_at = datetime.now(UTC)
        self._account_execution(execution, result, provider, model, start)
        execution.output_json = (
            {"answer": result.answer, "steps": [{"tool": s.tool, "arguments": s.arguments} for s in steps]} if log_outputs else {"steps": len(steps)}
        )
        if (check := getattr(result, "check", None)) is not None:
            execution.output_json = {**execution.output_json, "check": check}
        execution.metadata_json = _with_run_trace(execution.metadata_json, steps)
        sources = extract_sources(steps)
        handoffs, child_referrals = extract_handoffs(steps)
        referrals = [*referrals, *child_referrals]
        thread = self._record_thread_turns(
            thread,
            body,
            agent_slug,
            execution,
            result.answer,
            steps,
            sources,
            execution.total_tokens,
            handoffs=handoffs,
            referrals=referrals,
            parent_thread_id=parent_thread_id,
            record_user=record_user,
        )
        self.session.commit()
        # Only once the turn is committed: a poller that sees "completed" must find the answer in the thread.
        self._finish_progress(run_id, "completed")
        self.session.refresh(execution)
        self._emit_ai_event(execution, "completed", None)
        self._emit_budget_thresholds(execution)

        return {
            "answer": result.answer,
            "steps": [{"tool": s.tool, "arguments": s.arguments, "result": s.result} for s in steps],
            "sources": sources,
            "playbooks": playbooks_in_effect(thread, steps),
            "handoffs": handoffs,
            "referrals": referrals,
            "stoppedReason": result.stopped_reason,
            "executionId": str(execution.id),
            "threadId": str(thread.id) if thread is not None else None,
            "totalTokens": execution.total_tokens,
            "estimatedCostUsd": execution.estimated_cost_usd,
            **({"check": getattr(result, "check", None)} if getattr(result, "check", None) is not None else {}),
            **({"mood": mood.public()} if mood is not None else {}),
        }

    def _park_agent_run(
        self,
        *,
        provider,
        model,
        body: AIAgentRequest,
        thread,
        execution,
        result,
        steps: list,
        referrals: list[dict],
        agent_slug: str,
        start: float,
        run_id,
        log_outputs: bool,
        max_steps: int,
        entity_id,
        record_user: bool = True,
        emit: bool = True,
        parent: dict | None = None,
    ) -> dict:
        """The tail of a run that stopped on an "ask first" tool: store the user's turn, freeze the
        loop on the thread, leave the execution `awaiting_approval` (no completed_at), tell the
        event bus, and answer with the pending calls instead of an answer.

        `pending` in the answer is flattened: a hand-off that deferred shows as its specialist's own
        asks (`c1/c7`, tagged `via`). A specialist's park passes `emit=False` and its `parent`.
        """
        from marvin.services.ai.agent import flatten_pending
        from marvin.services.ai.threads import append_turn, create_thread, park_thread
        from marvin.services.event_bus_service.event_types import EventTypes

        if thread is None:
            thread = create_thread(self.session, self.group_id, self.user.id, agent_slug, body.message, body.entity_type, entity_id)
        if record_user:
            append_turn(self.session, thread, "user", body.message, meta=self._user_turn_meta(body))
        execution.status = EXECUTION_STATUS_AWAITING
        self._account_execution(execution, result, provider, model, start)
        execution.metadata_json = _with_run_trace({**(execution.metadata_json or {}), "thread_id": str(thread.id)}, steps)
        park_thread(
            self.session,
            thread,
            calls=result.pending_calls,
            convo=result.convo,
            execution_id=execution.id,
            run={
                "agent_slug": agent_slug,
                "max_steps": max_steps,
                "register": body.tone_register,
                "entity_type": body.entity_type,
                "entity_id": str(entity_id) if entity_id else None,
                "model": model,
                "asked": body.message,  # a resumed run has no new message: what the user named still decides manual-only loads
            },
            steps=steps,
            referrals=referrals,
            parent=parent,
        )
        self.session.commit()
        self._finish_progress(run_id, EXECUTION_STATUS_AWAITING)
        pending = flatten_pending((thread.pending_json or {}).get("calls"))
        if emit:
            self._emit_approval_event(EventTypes.approval_requested, thread, execution, pending)
        return {
            "answer": "",
            "steps": [{"tool": s.tool, "arguments": s.arguments, "result": s.result} for s in steps],
            "sources": [],
            "handoffs": [],
            "referrals": referrals,
            "stoppedReason": result.stopped_reason,
            "pending": pending,
            "executionId": str(execution.id),
            "threadId": str(thread.id),
            "totalTokens": execution.total_tokens,
            "estimatedCostUsd": None,
        }

    def _abandon_pending(self, thread) -> None:
        """A new message arrived on a parked thread: end the whole parked tree it belongs to — up to the
        conversation the decision is taken on, and down through every specialist parked under it. Each
        pending call is denied, each parked execution failed, each thread gets a short assistant turn
        (turns stay alternating) and its park cleared. approval_rejected fires once, on the root, with
        reason "abandoned". The new message then runs as usual; the agent asks again if it still needs
        the action.
        """
        from marvin.services.ai.agent import DECISION_DENY
        from marvin.services.ai.parked_runs import REASON_ABANDONED, end_tree, execution_of, root_of
        from marvin.services.ai.threads import pending_state
        from marvin.services.event_bus_service.event_types import EventTypes

        root, _ = root_of(self.session, thread)
        execution = execution_of(self.session, pending_state(root))
        calls = end_tree(self.session, root, REASON_ABANDONED, decided_by=self.user.id)
        decisions = {str(c.get("id")): DECISION_DENY for c in calls}
        self._emit_approval_event(EventTypes.approval_rejected, root, execution, calls, decisions, reason=REASON_ABANDONED)
        self.session.commit()

    # ── Helpers ────────────────────────────────────────────────────────

    def _fail_execution(self, execution, error: str, start: float) -> None:
        record_failure(self.session, execution, error or "", start)

    def _logging_policy(self) -> tuple[bool, bool]:
        return logging_policy(self.session, self.group_id)
