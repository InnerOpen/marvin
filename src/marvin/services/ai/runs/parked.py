"""Resuming a paused run."""

from fastapi import HTTPException, status

from marvin.schemas.group.ai_thread import AIThreadResumeRequest
from marvin.services.ai.tool_gateway import run_tool_limit


class ParkedRuns:
    """Decide the calls a paused run waits on, and carry it on, hand-offs included."""

    def decide_parked(self, thread_id: str, data: AIThreadResumeRequest, *, surface: str) -> dict:
        """`resume_thread`, recorded under `surface` (the approvals audit and the approval events): the Ask
        surface that sent it, or `push` for a notification's Approve / Deny (routes/users/push_controller.py),
        which is gated as the Ask page."""
        from marvin.core.config import get_app_settings
        from marvin.services.ai.agent import DECISION_APPROVE, DECISION_DENY, flatten_pending
        from marvin.services.ai.agents import may_talk
        from marvin.services.ai.parked_runs import REASON_EXPIRED, end_tree, execution_of, is_expired, root_of, tree_threads
        from marvin.services.ai.threads import pending_state
        from marvin.services.event_bus_service.event_types import EventTypes

        thread = self._thread_or_404(thread_id)
        self._require_thread_owner(thread)
        if pending_state(thread) is None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This thread has nothing waiting for approval.")
        root, prefix = root_of(self.session, thread)
        requested = {f"{prefix}{k}": v for k, v in data.decisions.items()}
        for t in tree_threads(self.session, root):
            self._require_thread_owner(t)
        pending = pending_state(root)
        spec = self._agent_or_404(root.agent_slug)
        role = self._user_role()
        # Resuming a paused conversation is agent chat from the surface that resumes it (the Ask page or
        # the bubble), gated like the original run.
        ok, reason = may_talk(spec, role, "agent")
        if not ok:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=reason)
        self._check_invocation_source(data.source, ("agent",))
        self._check_budget()
        if is_expired(root, int(get_app_settings().AI_PARKED_RUN_TTL_HOURS or 0)):
            execution = execution_of(self.session, pending)
            calls = end_tree(self.session, root, REASON_EXPIRED)
            self._emit_approval_event(
                EventTypes.approval_rejected, root, execution, calls, {str(c["id"]): DECISION_DENY for c in calls}, reason=REASON_EXPIRED
            )
            self.session.commit()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="This request expired before it was approved; send a new message instead."
            )
        if execution_of(self.session, pending) is None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="The paused run's execution record is gone; send a new message instead.")
        run = dict(pending.get("run") or {})
        # Refuse before anything is announced or cleared: the user can decide again once this is fixed.
        model = run.get("model") or spec.model_override or self._default_model()
        if not model:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No model configured. Set a default model on the provider.")
        self._require_tool_capable(self._agent_provider(), model)

        flat = flatten_pending(pending.get("calls"))
        if prefix and any(not str(c["id"]).startswith(prefix) for c in flat):
            # Decided on a specialist's thread, but the conversation above waits on more than this
            # specialist: deciding here would deny actions the user never saw. Decide them all there.
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"This decision belongs to the conversation that handed off ({root.id}), which waits on other actions too; decide there.",
            )
        decisions = {str(c["id"]): (DECISION_APPROVE if requested.get(str(c["id"])) == DECISION_APPROVE else DECISION_DENY) for c in flat}
        execution = execution_of(self.session, pending)
        for kind, event_type in ((DECISION_APPROVE, EventTypes.approval_granted), (DECISION_DENY, EventTypes.approval_rejected)):
            subset = [c for c in flat if decisions[str(c["id"])] == kind]
            if subset:
                self._emit_approval_event(event_type, root, execution, subset, decisions, surface=surface)

        body = self._resume_body(root, run, client_run_id=data.client_run_id)
        run_id, on_event = self._start_progress(body, root, execution)
        try:
            return self._resume_leg(root, pending, decisions, depth=0, on_event=on_event, run_id=run_id, surface=surface, chain=())
        except HTTPException as e:
            self._finish_progress(run_id, "failed", self._http_error_text(e))
            raise

    def _resume_leg(self, thread, pending: dict, decisions: dict[str, str], *, depth: int, on_event, run_id, surface: str, chain: tuple) -> dict:  # noqa: C901
        """Resume one parked run of a tree, children first.

        `decisions` are path-keyed relative to this run. Each hand-off call resumes its specialist
        (`_resume_child`): an answer becomes the call's output; a specialist that parks again keeps the
        call pending with a fresh snapshot. Then this run's loop continues once — or, while a specialist
        is still waiting, settles its own decisions and parks again without asking the model.
        """
        import time

        from marvin.services.ai.agent import (
            DECISION_APPROVE,
            DECISION_DENY,
            PENDING_CALL,
            STOPPED_AWAITING_APPROVAL,
            ResumeState,
            deserialize_pending,
            deserialize_steps,
            run_agent_loop,
            split_decisions,
        )
        from marvin.services.ai.base import deserialize_messages
        from marvin.services.ai.parked_runs import REASON_NOT_PERMITTED, execution_of, own_calls, record_approvals
        from marvin.services.ai.threads import clear_pending

        spec = self._agent_or_404(thread.agent_slug)
        execution = execution_of(self.session, pending)
        if execution is None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="The paused run's execution record is gone; send a new message instead.")
        run = dict(pending.get("run") or {})
        provider = self._agent_provider()
        model = run.get("model") or spec.model_override or self._default_model()
        if not model:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No model configured. Set a default model on the provider.")
        self._require_tool_capable(provider, model)

        # Rebound first, at the caller's current role: a hand-off this run may no longer make (its matrix now
        # blocks run_agent, or AI_HANDOFF_MAX_DEPTH was lowered) does not resume the specialist.
        tools, ctx = self._bind_agent_tools(provider, agent=spec, depth=depth, park_allowed=True)
        may_hand_off = "run_agent" in {t.name for t in tools}
        calls = deserialize_pending(pending.get("calls"))
        outputs: dict[str, str] = {}
        for call in calls:
            if call.kind == PENDING_CALL:
                continue
            if may_hand_off:
                outcome = self._resume_child(
                    call, split_decisions(decisions, call.id), depth=depth + 1, on_event=on_event, surface=surface, chain=(*chain, spec.slug)
                )
            else:
                outcome = self._end_child(call, REASON_NOT_PERMITTED, surface, "hand-offs are no longer permitted here")
            if outcome is not None:
                outputs[call.id] = self._json(outcome)
        own = {c.id: (DECISION_APPROVE if decisions.get(c.id) == DECISION_APPROVE else DECISION_DENY) for c in calls if c.kind == PENDING_CALL}
        record_approvals(execution, own_calls(pending), own, decided_by=self.user.id, surface=surface)

        body = self._resume_body(thread, run, client_run_id=None)
        ctx.execution_id = str(execution.id)
        ctx.tone_register = self._effective_register(run.get("register"), spec)
        ctx.playbooks = self._asking(ctx, run.get("asked"))
        if depth < self._handoff_max_depth() and may_hand_off:
            ctx.delegate = self._delegate_runner(
                parent_thread=thread, parent_body=body, parent_execution=execution, on_event=on_event, depth=depth, chain=(*chain, spec.slug)
            )
        parent = pending.get("parent")
        # The park is cleared before the loop: a provider failure leaves an open thread and a failed
        # execution, never a stale park.
        clear_pending(thread)
        execution.status = "running"
        self.session.commit()

        max_steps = int(run.get("max_steps") or self._agent_max_steps(body))
        _, log_outputs = self._logging_policy()
        start = time.monotonic()
        try:
            result = run_agent_loop(
                provider,
                model,
                [],
                tools,
                self._completion_opts(),
                max_steps=max_steps,
                on_event=on_event,
                resume=ResumeState(convo=deserialize_messages(pending.get("convo")), pending=calls, decisions=own, outputs=outputs),
                load_on_demand=self._tools_on_demand(spec.slug),
                tool_limit=run_tool_limit(self.session, self.group_id, thread, getattr(ctx, "playbooks", None)),
                **self._work_check(spec.slug, thread, ctx),
            )
        except HTTPException:
            raise
        except Exception as e:
            # The caller finishes the live steps (`resume_thread` on the HTTPException below).
            self._fail_execution(execution, str(e), start)
            self._emit_ai_event(execution, "failed", str(e))
            self._maybe_emit_quota(execution, str(e))
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"Agent failed: {e}") from e

        common = {
            "provider": provider,
            "model": model,
            "body": body,
            "thread": thread,
            "execution": execution,
            "result": result,
            "steps": [*deserialize_steps(pending.get("steps")), *result.steps],
            "referrals": [*(pending.get("referrals") or []), *ctx.referrals],
            "agent_slug": spec.slug,
            "start": start,
            "run_id": run_id,
            "log_outputs": log_outputs,
            "record_user": False,
        }
        if result.stopped_reason == STOPPED_AWAITING_APPROVAL:
            return self._park_agent_run(max_steps=max_steps, entity_id=run.get("entity_id"), emit=depth == 0, parent=parent, **common)
        return self._finish_agent_run(**common)

    def _resume_child(self, call, decisions: dict[str, str], *, depth: int, on_event, surface: str, chain: tuple) -> dict | None:
        """Resume the specialist a deferred hand-off call waits on. Returns the call's output (the
        specialist's answer, or an error the router answers around), or None when the specialist parked
        again — `call.child` then holds its fresh snapshot."""
        from marvin.db.models.groups.ai_threads import AIThreadModel
        from marvin.services.ai.agents import may_talk, resolve_agent
        from marvin.services.ai.parked_runs import REASON_FAILED, REASON_NOT_PERMITTED
        from marvin.services.ai.threads import pending_state

        child = call.child or {}
        slug = str(child.get("agent") or "")
        name = child.get("name") or slug
        thread = self.session.get(AIThreadModel, self._uuid_or_none(child.get("thread_id")))
        record = pending_state(thread) if thread is not None else None
        if record is None:
            return {"error": f"{name}'s paused request is gone; answer without it", "agent": slug}
        spec = resolve_agent(self.session, self.group_id, slug)
        ok, reason = may_talk(spec, self._user_role(), "agent") if spec is not None else (False, "the agent no longer exists")
        if not ok:
            return self._end_child(call, REASON_NOT_PERMITTED, surface, reason)
        try:
            res = self._resume_leg(
                thread, record, decisions, depth=depth, on_event=self._via_listener(on_event, spec.slug), run_id=None, surface=surface, chain=chain
            )
        except HTTPException as e:
            detail = e.detail if isinstance(e.detail, str) else self._json(e.detail)
            if pending_state(thread) is not None:
                # It failed before its own resume began (no model, agent disabled, …): end the park properly
                # rather than leave its execution waiting forever.
                return self._end_child(call, REASON_FAILED, surface, detail)
            return {"error": detail, "agent": spec.slug}
        if res.get("stoppedReason") == "awaiting_approval":
            call.child = self._handoff_record(spec, res)
            return None
        return self._handoff_output(spec, res)

    def _end_child(self, call, reason: str, surface: str, why: str) -> dict:
        """End the parked tree under a hand-off call without running it; the router hears why."""
        from marvin.db.models.groups.ai_threads import AIThreadModel
        from marvin.services.ai.parked_runs import REASON_NOT_PERMITTED, end_tree
        from marvin.services.ai.threads import pending_state

        child = call.child or {}
        slug = str(child.get("agent") or "")
        name = child.get("name") or slug
        thread = self.session.get(AIThreadModel, self._uuid_or_none(child.get("thread_id")))
        if thread is not None and pending_state(thread) is not None:
            end_tree(self.session, thread, reason, decided_by=self.user.id, surface=surface)
            self.session.commit()
        if reason == REASON_NOT_PERMITTED:
            return {"error": f"{name} is no longer permitted for this user ({why}); nothing it asked for was done", "agent": slug}
        return {"error": f"{name} could not continue ({why}); nothing it asked for was done", "agent": slug}
