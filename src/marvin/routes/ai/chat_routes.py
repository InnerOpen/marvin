"""Routes: chat and mood."""

from fastapi import HTTPException, status

from marvin.db.models.groups.ai_executions import AIExecutionModel
from marvin.schemas.group.ai_execution import AIAgentRequest, MoodRead, MoodResetRequest
from marvin.services.ai.agents import ROUTER_SLUG
from marvin.services.ai.executions import record_success
from marvin.services.ai.runs.access import RunAccess

from .operations_router import router


class ChatRoutes(RunAccess):
    """Plain chat, and the mood meter."""

    @router.post("/chat", summary="Plain chat completion (no tools, no RAG)")
    def chat(self, body: AIAgentRequest) -> dict:
        """A straight conversational completion — NO tools, NO retrieval — so any model works,
        including text-only Ollama models (gemma, phi) that can't run the agent. Not grounded in
        workspace content (use `/ask` for that); this is just talking to the model.
        """
        import time
        from datetime import UTC, datetime

        from marvin.core.config import get_app_settings
        from marvin.services.ai.base import CompletionOptions, Message
        from marvin.services.ai.factory import AIDisabledError, get_workspace_ai_provider
        from marvin.services.ai.operations.base import ROLE_VIEWER

        # VIEWER or higher — chat is read-only (it changes nothing).
        if self._user_role() < ROLE_VIEWER:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="VIEWER role or higher required.")

        body.source = self._check_invocation_source(body.source, ("editor", "api", "agent", "mcp"))
        self._check_budget()

        try:
            provider = get_workspace_ai_provider(self.session, self.group_id)
        except AIDisabledError as e:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e)) from e
        except Exception as e:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=f"AI provider error: {e}") from e

        model = body.model_override or self._default_model()
        if not model:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No model configured.")

        from marvin.services.ai.agents import model_agent_system_prompt

        _app = get_app_settings()
        assistant_name, persona_prompt = self._persona()
        system = model_agent_system_prompt(assistant_name, gloomy=assistant_name == "Marvin", router_name=assistant_name)
        # Same tone resolution as the default agent: the caller's tone, else the workspace default.
        system += self._register_clause(body.tone_register or self._default_register(), persona_prompt)
        messages = [Message(role="system", content=system), Message(role="user", content=body.message)]

        log_inputs, log_outputs = self._logging_policy()
        execution = AIExecutionModel(
            session=self.session,
            group_id=self.group_id,
            operation_slug="chat",
            provider_type=provider.provider_type,
            model_id=model,
            status="running",
            triggered_by=self.user.id,
            trigger_type=body.source,
            input_json={"message": body.message} if log_inputs else None,
        )
        execution.started_at = datetime.now(UTC)
        self.session.add(execution)
        self.session.commit()

        start = time.monotonic()
        try:
            opts = CompletionOptions(
                temperature=_app.AI_DEFAULT_TEMPERATURE,
                max_tokens=self._max_output_tokens(),
            )
            result = provider.complete(messages, model, opts)
        except Exception as e:
            self._fail_execution(execution, str(e), start)
            self._emit_ai_event(execution, "failed", str(e))
            self._maybe_emit_quota(execution, str(e))
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"Chat failed: {e}") from e

        record_success(execution, provider.provider_type, model, start, result)
        execution.output_json = {"reply": result.content} if log_outputs else None
        self.session.commit()
        self._emit_ai_event(execution, "completed", None)
        self._emit_budget_thresholds(execution)

        return {
            "reply": result.content,
            "model": model,
            "totalTokens": result.total_tokens,
            "estimatedCostUsd": execution.estimated_cost_usd,
            "executionId": str(execution.id),
        }

    @router.get("/mood", summary="The Social Battery: how an agent feels about you right now")
    def read_mood(self, agent: str = ROUTER_SLUG) -> MoodRead:
        """`level` (0–100, null when the character hides its meter), `band` (low | neutral | high) and `visible`, for the
        caller and the named agent; `enabled: false` while the workspace keeps the Social Battery off. It's a game: the
        meter changes greetings and asides, never the help, and `POST /mood/reset` starts it over."""
        from marvin.services.ai import mood

        spec = self._agent_or_404(agent)
        settings = self._mood_settings(spec)
        if settings is None:
            return MoodRead(agent=spec.slug, enabled=False)
        state = mood.current(self.session, self.group_id, self.user.id, spec.slug, settings)
        return MoodRead(agent=spec.slug, enabled=True, **state.public())

    @router.post("/mood/reset", summary="Reset our relationship: the agent's meter about you starts over")
    def reset_mood(self, body: MoodResetRequest) -> MoodRead:
        """Back to the middle with no past, for the caller and the named agent — the person's own meter only."""
        from marvin.services.ai import mood

        spec = self._agent_or_404(body.agent)
        mood.reset(self.session, self.group_id, self.user.id, spec.slug)
        return self.read_mood(spec.slug)
