"""Running an agent."""

from fastapi import HTTPException, status

from marvin.db.models.groups.ai_executions import AIExecutionModel
from marvin.schemas.group.ai_execution import AIAgentRequest
from marvin.services.ai.executions import record_success
from marvin.services.ai.tool_gateway import run_tool_limit

from .constants import NEW_THREAD

# A new message on a thread that is parked for approval: "deny" denies the pending calls, clears the
# park and runs the message (the agent asks again if it still needs the action); "reject" refuses the
# message with 409 until the pending calls are decided.
PARKED_THREAD_ON_NEW_MESSAGE = "deny"


class AgentLoop:
    """One agent turn, from the request to the recorded result; tool-calling or plain."""

    def _run_agent_core(
        self,
        *,
        provider,
        model,
        system: str,
        body: AIAgentRequest,
        entity_id,
        tools: list,
        max_steps: int,
        operation_slug: str,
        agent_slug: str,
        ctx=None,
        on_event=None,
        parent_thread_id=None,
        execution_meta: dict | None = None,
        handoff_chain: tuple = (),
        mood=None,
    ) -> dict:
        """The shared tail of every persona run: context block, history, execution row, loop, bookkeeping.
        `mood` is the Social Battery's state for this message (`_mood_for_run`), carried back on the reply.

        `ctx` is the ToolContext the tools were bound with (hand-offs hang the delegate on it and read
        its referrals). A delegated child run passes `on_event` (the parent's listener, tagged `via`),
        `parent_thread_id` (so its thread hangs off the router's), `execution_meta` and the agents
        above it (`handoff_chain`). A child that stops on an ask parks quietly on its own thread,
        pointing up; the parent's hand-off call then defers (slice C2).
        """
        import time
        from datetime import UTC, datetime

        from marvin.services.ai.agent import STOPPED_AWAITING_APPROVAL, run_agent_loop
        from marvin.services.ai.base import Message
        from marvin.services.ai.threads import create_thread, pending_state

        names = {t.name for t in tools}
        depth = getattr(ctx, "depth", 0) if ctx is not None else 0
        thread = self._thread_for_run(body, agent_slug)
        if thread is not None and depth == 0 and pending_state(thread):
            if PARKED_THREAD_ON_NEW_MESSAGE == "reject":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT, detail="This thread is waiting for your approval; decide the pending actions first."
                )
            self._abandon_pending(thread)
        # Ground the run in what the user is looking at. Prefer a pre-assembled context block
        # (title/status/fields/attachments) so the agent can answer immediately; fall back to the
        # bare id hint when we can't assemble one, so it can still fetch the entity itself.
        context_block = self._agent_context_block(body.entity_type, entity_id)
        attached = self._attached_assets(body.attachments)
        # Environment facts come first, the agent's own persona after: what "the RAG" means here and which
        # of the bound tools answers which kind of question.
        if ctx is not None:  # the user's latest message decides which manual-only Playbook they named
            ctx.playbooks = self._asking(ctx, body.message)
        system = self._framed(system, *self._system_frame(names, agent_slug))
        system += self._thread_playbooks_block(thread, names, getattr(ctx, "playbooks", None))
        user_msg = body.message
        if context_block:
            system += (
                "\n\n## What the user is currently looking at\n"
                f"{context_block}\n"
                "This is a summary, not the whole record — use the tools when you need more "
                "detail, related content, or anything not shown above. When the user says "
                '"this"/"it" without naming something, they mean this.'
            )
        elif body.entity_type and entity_id:
            user_msg += f"\n\n(Context: the user is currently looking at {body.entity_type} {entity_id}.)"
        if attached:
            system += self._attachments_block(attached, names)
        messages = [
            Message(role="system", content=system),
            *self._run_history(body, thread, agent_slug),
            Message(role="user", content=user_msg),
        ]

        # A new thread is opened before the loop: a router's hand-offs hang their child threads off it,
        # and its id is known while the run is in flight, so a client that navigates away mid-run (the
        # bubble) can find the answer there afterwards. A failed run drops it again.
        opened_here = False
        if thread is None and body.thread_id == NEW_THREAD:
            thread = create_thread(
                self.session, self.group_id, self.user.id, agent_slug, body.message, body.entity_type, entity_id, parent_thread_id=parent_thread_id
            )
            opened_here = True

        log_inputs, log_outputs = self._logging_policy()
        execution = AIExecutionModel(
            session=self.session,
            group_id=self.group_id,
            operation_slug=operation_slug,
            provider_type=provider.provider_type,
            model_id=model,
            status="running",
            triggered_by=self.user.id,
            trigger_type=body.source,
            entity_type=body.entity_type,
            entity_id=entity_id,
            input_json={"message": body.message} if log_inputs else None,
            metadata_json=self._run_meta(execution_meta, thread),
        )
        execution.started_at = datetime.now(UTC)
        self.session.add(execution)
        self.session.commit()
        if ctx is not None:
            ctx.execution_id = str(execution.id)  # tools spawning executions link them back here

        start = time.monotonic()
        run_id, local_on_event = self._start_progress(body, thread, execution)
        on_event = local_on_event or on_event
        if ctx is not None and depth < self._handoff_max_depth() and "run_agent" in names:
            ctx.delegate = self._delegate_runner(
                parent_thread=thread,
                parent_body=body,
                parent_execution=execution,
                on_event=on_event,
                depth=depth,
                chain=(*handoff_chain, agent_slug),
            )
        try:
            result = run_agent_loop(
                provider,
                model,
                messages,
                tools,
                self._completion_opts(),
                max_steps=max_steps,
                on_event=on_event,
                load_on_demand=self._tools_on_demand(agent_slug),
                tool_limit=run_tool_limit(self.session, self.group_id, thread, getattr(ctx, "playbooks", None)),
                **self._work_check(agent_slug, thread, ctx),
            )
        except HTTPException as e:
            self._finish_progress(run_id, "failed", self._http_error_text(e))
            self._discard_empty_thread(thread if opened_here else None)
            raise
        except Exception as e:
            self._finish_progress(run_id, "failed", f"Agent failed: {e}")
            self._fail_execution(execution, str(e), start)
            self._discard_empty_thread(thread if opened_here else None)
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
            "steps": list(result.steps),
            "referrals": list(ctx.referrals) if ctx is not None else [],
            "agent_slug": agent_slug,
            "start": start,
            "run_id": run_id,
            "log_outputs": log_outputs,
        }
        if result.stopped_reason == STOPPED_AWAITING_APPROVAL:
            parent = None
            if depth > 0 and parent_thread_id:
                parent = {"thread_id": parent_thread_id, "execution_id": (execution_meta or {}).get("parent_execution_id")}
            # A specialist's ask is announced once, by the conversation it is carried up to.
            return self._park_agent_run(max_steps=max_steps, entity_id=entity_id, emit=depth == 0, parent=parent, **common)
        return self._finish_agent_run(parent_thread_id=parent_thread_id, mood=mood, **common)

    def _run_model_agent(
        self, spec, provider, model: str, system: str, body: AIAgentRequest, parent_thread_id=None, execution_meta: dict | None = None
    ) -> dict:
        """A `model` agent: plain completion with the agent's prompt and the caller's history; no tools."""
        import time
        from datetime import UTC, datetime

        from marvin.core.config import get_app_settings
        from marvin.services.ai.base import CompletionOptions, Message
        from marvin.services.ai.threads import create_thread

        _app = get_app_settings()
        thread = self._thread_for_run(body, spec.slug)
        messages = [
            Message(role="system", content=system),
            *self._run_history(body, thread, spec.slug),
            Message(role="user", content=body.message),
        ]
        # Opened before the completion for the same reason as in _run_agent_core: the id is known mid-run.
        opened_here = False
        if thread is None and body.thread_id == NEW_THREAD:
            thread = create_thread(
                self.session, self.group_id, self.user.id, spec.slug, body.message, body.entity_type, parent_thread_id=parent_thread_id
            )
            opened_here = True
        log_inputs, log_outputs = self._logging_policy()
        execution = AIExecutionModel(
            session=self.session,
            group_id=self.group_id,
            operation_slug=f"agent:{spec.slug}",
            provider_type=provider.provider_type,
            model_id=model,
            status="running",
            triggered_by=self.user.id,
            trigger_type=body.source,
            input_json={"message": body.message} if log_inputs else None,
            metadata_json=self._run_meta(execution_meta, thread),
        )
        execution.started_at = datetime.now(UTC)
        self.session.add(execution)
        self.session.commit()
        start = time.monotonic()
        run_id, _ = self._start_progress(body, thread, execution)
        try:
            opts = CompletionOptions(temperature=_app.AI_DEFAULT_TEMPERATURE, max_tokens=self._max_output_tokens())
            result = provider.complete(messages, model, opts)
        except Exception as e:
            self._finish_progress(run_id, "failed", f"Agent failed: {e}")
            self._fail_execution(execution, str(e), start)
            self._emit_ai_event(execution, "failed", str(e))
            self._maybe_emit_quota(execution, str(e))
            self._discard_empty_thread(thread if opened_here else None)
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"Agent failed: {e}") from e
        record_success(execution, provider.provider_type, model, start, result)
        execution.output_json = {"answer": result.content} if log_outputs else None
        thread = self._record_thread_turns(
            thread, body, spec.slug, execution, result.content, [], [], result.total_tokens, parent_thread_id=parent_thread_id
        )
        self.session.commit()
        self._finish_progress(run_id, "completed")
        self.session.refresh(execution)
        self._emit_ai_event(execution, "completed", None)
        self._emit_budget_thresholds(execution)
        return {
            "answer": result.content,
            "steps": [],
            "sources": [],
            "stoppedReason": "final",
            "executionId": str(execution.id),
            "threadId": str(thread.id) if thread is not None else None,
            "totalTokens": result.total_tokens,
            "estimatedCostUsd": execution.estimated_cost_usd,
        }
