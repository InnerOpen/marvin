"""Hand-off from one agent's run to another's."""

from fastapi import HTTPException

from marvin.schemas.group.ai_execution import AIAgentRequest

from .constants import DELEGATED_MAX_STEPS, DELEGATED_MAX_STEPS_CAP, NEW_THREAD
from .prompting import _own_character


class Delegation:
    """One agent handing work to another."""

    @staticmethod
    def _json(value) -> str:
        import json

        return json.dumps(value)

    @staticmethod
    def _uuid_or_none(value):
        from marvin.core.coerce import as_uuid

        return as_uuid(value)

    def _delegate_runner(self, *, parent_thread, parent_body: AIAgentRequest, parent_execution, on_event, depth: int = 0, chain: tuple = ()):
        """The child runner a router run hangs on its ToolContext: `run(slug, message, max_steps) -> dict`.

        Runs the specialist for real through `_run_agent_core` (its own matrix at `depth + 1`) on a child
        thread per (parent thread, specialist, user) — reused on later hand-offs, and what "Continue
        with X" opens. Never raises an error: the model sees an error dict and answers around it. The
        one exception is `ToolDeferred`: the specialist parked on its own "ask first" call (only when
        the parent has a thread to carry the ask up to), and the loop pends the hand-off (slice C2).
        """
        import json

        from marvin.services.ai.agent import STOPPED_AWAITING_APPROVAL, ToolDeferred
        from marvin.services.ai.agents import may_talk, resolve_agent
        from marvin.services.ai.threads import child_thread_for, pending_state

        role = self._user_role()
        parent_id = str(parent_thread.id) if parent_thread is not None else None
        child_depth = depth + 1

        def run(slug: str, message: str, max_steps: int | None = None) -> dict:
            spec = resolve_agent(self.session, self.group_id, slug)
            if spec is None:
                return {"error": f"unknown agent '{slug}' — call list_agents", "agent": slug}
            if spec.slug in chain:
                return {"error": f"'{spec.slug}' is already part of this hand-off — answer with what you have", "agent": spec.slug}
            ok, reason = may_talk(spec, role, "agent")
            if not ok:
                return {"error": reason, "agent": spec.slug}
            if not message:
                return {"error": "message is required", "agent": spec.slug}
            child = child_thread_for(self.session, parent_thread, spec.slug, self.user.id) if parent_thread is not None else None
            if child is not None and pending_state(child):
                # The same specialist twice in one turn while its first request waits on the user: running
                # it again would abandon that request.
                return {
                    "error": f"{spec.name} is already waiting for the user's approval on an earlier request — do not ask it again now",
                    "agent": spec.slug,
                }
            try:
                self._check_budget()
                provider = self._agent_provider()
                model = spec.model_override or self._default_model()
                if not model:
                    return {"error": "no model configured", "agent": spec.slug}
                child_body = AIAgentRequest(
                    message=message,
                    source="agent",
                    thread_id=str(child.id) if child is not None else (NEW_THREAD if parent_thread is not None else None),
                    max_steps=min(int(max_steps or DELEGATED_MAX_STEPS), DELEGATED_MAX_STEPS_CAP),
                    register=parent_body.tone_register,
                    entity_type=parent_body.entity_type,
                    entity_id=parent_body.entity_id,
                    attachments=parent_body.attachments,
                )
                meta = {"parent_execution_id": str(parent_execution.id)}
                if parent_id:
                    meta["parent_thread_id"] = parent_id
                child_on_event = self._via_listener(on_event, spec.slug)
                assistant_name, persona_prompt = self._persona()
                persona_prompt = _own_character(spec, persona_prompt)
                register = self._effective_register(parent_body.tone_register, spec)
                system = self._named_agent_instructions(spec, assistant_name) + self._register_clause(register, persona_prompt)
                if spec.kind == "model":
                    res = self._run_model_agent(spec, provider, model, system, child_body, parent_thread_id=parent_id, execution_meta=meta)
                else:
                    self._require_tool_capable(provider, model)
                    entity_id = self._resolve_entity_id(child_body.entity_type, child_body.entity_id)
                    # The specialist may park only when there is a conversation to carry its ask up to.
                    tools, child_ctx = self._bind_agent_tools(provider, agent=spec, depth=child_depth, park_allowed=parent_thread is not None)
                    child_ctx.tone_register = register
                    res = self._run_agent_core(
                        provider=provider,
                        model=model,
                        system=system,
                        body=child_body,
                        entity_id=entity_id,
                        tools=tools,
                        max_steps=child_body.max_steps,
                        operation_slug=f"agent:{spec.slug}",
                        agent_slug=spec.slug,
                        ctx=child_ctx,
                        on_event=child_on_event,
                        parent_thread_id=parent_id,
                        execution_meta=meta,
                        handoff_chain=chain,
                    )
            except HTTPException as e:
                return {"error": e.detail if isinstance(e.detail, str) else json.dumps(e.detail), "agent": spec.slug}
            if res.get("stoppedReason") == STOPPED_AWAITING_APPROVAL:
                raise ToolDeferred(self._handoff_record(spec, res))
            return self._handoff_output(spec, res)

        return run

    def _handoff_record(self, spec, res: dict) -> dict:
        """The `child` of a deferred hand-off call: the specialist, its parked thread and execution, and a
        snapshot of its own (possibly nested) pending calls — what the root's card flattens."""
        from marvin.db.models.groups.ai_threads import AIThreadModel
        from marvin.services.ai.threads import pending_state

        thread = self.session.get(AIThreadModel, self._uuid_or_none(res.get("threadId")))
        record = pending_state(thread) if thread is not None else None
        return {
            "agent": spec.slug,
            "name": spec.name,
            "thread_id": res.get("threadId"),
            "execution_id": res.get("executionId"),
            "calls": list((record or {}).get("calls") or []),
        }

    @staticmethod
    def _handoff_output(spec, res: dict) -> dict:
        """What `run_agent` returns to the router once the specialist answered."""
        return {
            "agent": spec.slug,
            "answer": res.get("answer"),
            "steps": [{"tool": s.get("tool"), "arguments": s.get("arguments")} for s in res.get("steps") or []],
            "referrals": res.get("referrals") or [],
            "threadId": res.get("threadId"),
            "executionId": res.get("executionId"),
            "totalTokens": res.get("totalTokens"),
        }

    @staticmethod
    def _via_listener(on_event, slug: str):
        """The parent's listener for a specialist's events, tagged `via` (innermost agent) and `viaChain`
        (outermost first). The specialist's own `awaiting_approval` is dropped: the parent announces the
        flattened asks itself."""
        if on_event is None:
            return None

        def listen(ev: dict) -> None:
            if ev.get("type") == "awaiting_approval":
                return
            on_event({**ev, "via": ev.get("via") or slug, "viaChain": [slug, *(ev.get("viaChain") or [])]})

        return listen
