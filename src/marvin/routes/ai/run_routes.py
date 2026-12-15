"""Routes: agent runs and threads."""

from fastapi import HTTPException, status

from marvin.schemas.group.ai_execution import AIAgentRequest
from marvin.schemas.group.ai_thread import AIThreadDetail, AIThreadRead, AIThreadResumeRequest, AIThreadUpdate
from marvin.services.ai.mood import prompt_line
from marvin.services.ai.runs.access import RunAccess
from marvin.services.ai.runs.parked import ParkedRuns
from marvin.services.ai.runs.prompting import _own_character

from .operations_router import router


class RunRoutes(ParkedRuns, RunAccess):
    """Run a named agent, its Ask threads, and resume a paused run."""

    @router.post("/agents/{slug}/run", summary="Run a named agent (built-in or workspace-defined)")
    def run_named_agent(self, slug: str, body: AIAgentRequest) -> dict:
        """Same loop as `/agent`, shaped by the agent: its prompt, model, tool allowlist and write policy.

        Who may talk to it is the agent's `min_role`; what it may *do* is still bound by the caller's
        own role (a VIEWER running `marvin` gets its read-only tools). `model` agents are a plain
        completion — no tools, no retrieval.
        """
        from marvin.services.ai.agents import may_talk
        from marvin.services.ai.operations.base import execution_source

        spec = self._agent_or_404(slug)
        role = self._user_role()
        ok, reason = may_talk(spec, role, execution_source(body.source))
        if not ok:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=reason)
        body.source = self._check_invocation_source(body.source, ("agent", "editor", "api", "mcp"))
        self._check_budget()

        provider = self._agent_provider()
        model = body.model_override or spec.model_override or self._default_model()
        if not model:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No model configured. Set a default model on the provider.")

        assistant_name, persona_prompt = self._persona()
        persona_prompt = _own_character(spec, persona_prompt)
        register = self._effective_register(body.tone_register, spec)
        mood_state = self._mood_for_run(spec, body)
        system = self._named_agent_instructions(spec, assistant_name) + self._register_clause(register, persona_prompt, prompt_line(mood_state))
        if spec.kind == "model":
            return self._run_model_agent(spec, provider, model, system, body)

        self._require_tool_capable(provider, model)
        entity_id = self._resolve_entity_id(body.entity_type, body.entity_id)
        # The agent's matrix decides per tool; a write still needs the caller to be AUTHOR+. "Ask first"
        # tools are bound only when there is a thread to park the run on (NEW_THREAD counts).
        tools, ctx = self._bind_agent_tools(provider, agent=spec, park_allowed=bool(body.thread_id))
        ctx.tone_register = register
        max_steps = self._agent_max_steps(body)
        return self._run_agent_core(
            provider=provider,
            model=model,
            system=system,
            body=body,
            entity_id=entity_id,
            tools=tools,
            max_steps=max_steps,
            operation_slug=f"agent:{spec.slug}",
            agent_slug=spec.slug,
            ctx=ctx,
            mood=mood_state,
        )

    # ── Threads (server-side Ask conversations) ─────────────────────────
    # Any future literal `/threads/<word>` route must be declared before `/threads/{thread_id}`.

    @router.get("/threads", response_model=list[AIThreadRead], summary="List my Ask threads (admins: every thread)")
    def list_threads(self, agent: str | None = None, limit: int = 50, children: bool = False, q: str | None = None) -> list[AIThreadRead]:
        """Top-level threads, every agent's unless `agent` is given.

        `children=true` adds the specialist threads opened by hand-offs (each with `parentThreadId` and
        `parentTitle`) under the listed ones; `limit` counts the listed threads, not their children.
        With `agent`, that agent's hand-off threads count as listed too.

        `q` searches instead: the threads whose title or any message contains it (case-insensitive, two characters
        at least), hand-offs included, newest first, each with `match` — the words around the first hit in its
        messages (null when only the title matched).
        """
        from marvin.services.ai.threads import list_threads, search_threads

        if q is not None and q.strip():
            found = search_threads(self.session, self.group_id, self.user.id, q, see_all=self._sees_all_threads(), agent_slug=agent, limit=limit)
            return [AIThreadRead.model_validate(r) for r in found]
        rows = list_threads(
            self.session, self.group_id, self.user.id, see_all=self._sees_all_threads(), agent_slug=agent, limit=limit, include_children=children
        )
        return [AIThreadRead.model_validate(r) for r in rows]

    @router.get("/threads/{thread_id}", response_model=AIThreadDetail, summary="Get a thread with its messages")
    def get_thread(self, thread_id: str) -> AIThreadDetail:
        thread = self._thread_or_404(thread_id)
        return self._thread_detail(thread)

    @router.patch("/threads/{thread_id}", response_model=AIThreadRead, summary="Rename a thread")
    def update_thread(self, thread_id: str, data: AIThreadUpdate) -> AIThreadRead:
        thread = self._thread_or_404(thread_id)
        if "title" in data.model_fields_set:
            thread.title = (data.title or "").strip() or None
        self.session.commit()
        self.session.refresh(thread)
        return AIThreadRead.model_validate(thread)

    @router.delete("/threads/{thread_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a thread")
    def delete_thread(self, thread_id: str) -> None:
        """Delete a thread; the Ask files only it carried go to the Trash (restorable), library assets stay."""
        from marvin.services.assets.scope import trash_thread_files

        thread = self._thread_or_404(thread_id)
        trash_thread_files(self.session, self.group_id, thread, actor_id=self.user.id, event_bus=self.event_bus)
        self.session.delete(thread)
        self.session.commit()

    @router.post("/threads/{thread_id}/resume", summary="Decide the calls a paused run is waiting on and continue it")
    def resume_thread(self, thread_id: str, data: AIThreadResumeRequest) -> dict:
        """Continue a run parked by an "ask first" tool: approved calls run, denied ones tell the model
        the user declined, and the loop goes on — on the same execution row, in the same thread. Only
        the thread's owner may decide (admins see the thread but cannot approve on its behalf). A
        missing decision is a deny. The run may park again; the response has the same shape as a run.

        A specialist's ask carried up through a hand-off (slice C2) is decided here too: its id is a path
        (`c1/c7`). The specialist resumes first on its own thread and execution; its answer becomes the
        hand-off's result and the router finishes once. Resuming on the specialist's own thread forwards
        to the root conversation (ids translated), so one place decides; the answer is the root's.
        Permissions are taken at decision time, never widened: the owner of every thread involved, the
        caller may still talk to each agent, and each run's tools rebound at the caller's current role.
        """
        return self.decide_parked(thread_id, data, surface=data.source)
