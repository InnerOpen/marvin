"""Reading and writing Ask threads for a run."""

from fastapi import HTTPException, status

from marvin.schemas.group.ai_execution import AIAgentRequest
from marvin.schemas.group.ai_thread import AIThreadDetail, AIThreadMessageRead

from .constants import NEW_THREAD


class ThreadBook:
    """An Ask thread: who may see it, its history and the turns a run adds."""

    def _require_thread_owner(self, thread) -> None:
        if str(thread.created_by) != str(self.user.id):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the thread's owner can decide its pending actions.")

    @staticmethod
    def _resume_body(thread, run: dict, client_run_id: str | None = None) -> AIAgentRequest:
        """The request a parked run is resumed as: its last user turn and its own stored parameters."""
        last_user = next((m.content for m in sorted(thread.messages, key=lambda m: m.seq, reverse=True) if m.role == "user"), "")
        return AIAgentRequest(
            message=last_user,
            source="agent",
            thread_id=str(thread.id),
            max_steps=run.get("max_steps"),
            register=run.get("register"),
            entity_type=run.get("entity_type"),
            entity_id=run.get("entity_id"),
            client_run_id=client_run_id,
        )

    # ── Thread helpers ─────────────────────────────────────────────────

    def _sees_all_threads(self) -> bool:
        from marvin.services.ai.operations.base import ROLE_ADMIN

        return self._user_role() >= ROLE_ADMIN

    def _thread_or_404(self, thread_id: str, agent_slug: str | None = None):
        from marvin.services.ai.threads import ThreadAgentMismatch, ThreadNotFound, resolve_thread

        try:
            return resolve_thread(self.session, self.group_id, thread_id, self.user.id, see_all=self._sees_all_threads(), agent_slug=agent_slug)
        except ThreadNotFound:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"No thread '{thread_id}'.") from None
        except ThreadAgentMismatch as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from None

    def _thread_detail(self, thread) -> AIThreadDetail:
        from marvin.services.ai.agent import flatten_pending
        from marvin.services.ai.parked_runs import root_of
        from marvin.services.ai.threads import pending_state

        detail = AIThreadDetail.model_validate(thread)
        detail.messages = [AIThreadMessageRead.model_validate(m) for m in sorted(thread.messages, key=lambda m: m.seq)]
        record = pending_state(thread)
        detail.pending = flatten_pending((record or {}).get("calls"))
        if record is not None:
            root, _ = root_of(self.session, thread)
            detail.root_thread_id = root.id if root is not thread else None
        return detail

    def _thread_for_run(self, body: AIAgentRequest, agent_slug: str):
        """The existing thread this run continues, or None (stateless, or a thread to open after the run)."""
        if not body.thread_id or body.thread_id == NEW_THREAD:
            return None
        return self._thread_or_404(body.thread_id, agent_slug=agent_slug)

    def _run_history(self, body: AIAgentRequest, thread, agent_slug: str) -> list:
        """History for the model: the thread's stored turns when there is one, else the client's replay.

        A conversation with no turns yet opens with the greeting the bubble showed, as the assistant's turn, when
        the client names one that is really among that agent's greetings — so a "yes" to it means something. It is
        the model's context for this run only; the thread stores the user's message and the answer, nothing more.
        """
        from marvin.services.ai.base import Message
        from marvin.services.ai.bubble_lines import shown_greeting
        from marvin.services.ai.budget import agent_limit
        from marvin.services.ai.threads import history_rows

        turns = agent_limit(self.session, self.group_id, "history_turns")
        history = self._bounded_history(history_rows(thread, limit=turns) if thread is not None else body.history, turns)
        if history or not body.greeting:
            return history
        greeting = shown_greeting(self.session, self.group_id, agent_slug, body.greeting)
        return [Message(role="assistant", content=greeting)] if greeting else history

    def _record_thread_turns(
        self,
        thread,
        body: AIAgentRequest,
        agent_slug: str,
        execution,
        answer: str,
        steps,
        sources: list[dict],
        tokens: int,
        *,
        handoffs: list[dict] | None = None,
        referrals: list[dict] | None = None,
        parent_thread_id=None,
        record_user: bool = True,
    ):
        """After a successful run: open the thread if this is its first turn, then store question + answer.

        Hand-offs and referrals land in the assistant turn's meta only when there are any, so a plain
        turn's meta keeps its two-key shape. A resumed run passes `record_user=False`: its user turn
        was stored when the run parked.
        """
        from marvin.services.ai.threads import append_turn, create_thread, touch

        if thread is None:
            if body.thread_id != NEW_THREAD:
                return None
            thread = create_thread(
                self.session,
                self.group_id,
                self.user.id,
                agent_slug,
                body.message,
                body.entity_type,
                execution.entity_id,
                parent_thread_id=parent_thread_id,
            )
        from marvin.services.playbooks.memory import META_KEY as PLAYBOOKS_META
        from marvin.services.playbooks.memory import in_effect

        _, log_outputs = self._logging_policy()
        meta: dict = {"sources": sources, "totalTokens": tokens}
        if remembered := in_effect(thread, steps):  # the Playbooks this reply used; later turns re-include them
            meta[PLAYBOOKS_META] = remembered
        if handoffs:
            meta["handoffs"] = handoffs
        if referrals:
            meta["referrals"] = referrals
        if record_user:
            append_turn(self.session, thread, "user", body.message, meta=self._user_turn_meta(body))
        append_turn(
            self.session,
            thread,
            "assistant",
            answer or "",
            steps=steps,
            meta=meta,
            execution_id=execution.id,
            log_outputs=log_outputs,
        )
        touch(thread, tokens)
        execution.metadata_json = {**(execution.metadata_json or {}), "thread_id": str(thread.id)}
        self.session.commit()
        return thread

    @staticmethod
    def _run_meta(execution_meta: dict | None, thread) -> dict | None:
        """A run's execution metadata, naming its thread from the start rather than only when it ends,
        so a run a restart kills is closed on its thread by the next process (services/ai/interrupted_runs.py)."""
        if thread is None:
            return execution_meta
        return {**(execution_meta or {}), "thread_id": str(thread.id)}

    def _discard_empty_thread(self, thread) -> None:
        """Drop a thread a router run opened before its loop failed, so no empty thread is left behind."""
        if thread is None or thread.messages:
            return
        self.session.delete(thread)
        self.session.commit()
