"""Which provider and model a run uses."""

from fastapi import HTTPException, status


class RunModels:
    """The workspace's provider and model, and what that model can do."""

    def _configured_provider(self):
        """The workspace's provider, or None when AI is off or not configured. Anything else (a secret that won't
        resolve, a broken plugin, a database error) is a 503, not an "unconfigured" workspace."""
        from marvin.services.ai.addresses import AddressRefusedError
        from marvin.services.ai.factory import AIConfigError, AIDisabledError, get_workspace_ai_provider

        try:
            return get_workspace_ai_provider(self.session, self.group_id)
        except AddressRefusedError as e:  # configured, but refused: say why rather than carry on without AI
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=f"AI provider error: {e}") from e
        except (AIDisabledError, AIConfigError) as e:
            self.logger.info("No AI provider for workspace %s: %s", self.group_id, e)
            return None
        except Exception as e:
            self.logger.error("AI provider error for workspace %s: %s", self.group_id, e, exc_info=True)
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=f"AI provider error: {e}") from e

    def _agent_provider(self):
        from marvin.services.ai.factory import AIDisabledError, get_workspace_ai_provider

        try:
            return get_workspace_ai_provider(self.session, self.group_id)
        except AIDisabledError as e:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e)) from e
        except Exception as e:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=f"AI provider error: {e}") from e

    def _completion_opts(self):
        from marvin.core.config import get_app_settings
        from marvin.services.ai.base import CompletionOptions

        _app = get_app_settings()
        return CompletionOptions(temperature=_app.AI_DEFAULT_TEMPERATURE, max_tokens=self._max_output_tokens())

    def _require_tool_capable(self, provider, model: str) -> None:
        """Gate the agent to a tool-capable provider/model. Consumes AIModelModel.supports_tools
        when the model is registered (else trusts the provider-level capability)."""
        if not getattr(provider, "supports_tool_calls", False):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"The '{provider.provider_type}' provider does not support tool calling. The agent "
                    "needs a tool-capable provider (OpenAI, Azure, Anthropic, or Ollama)."
                ),
            )
        from marvin.db.models.groups.ai_providers import AIModelModel

        row = self.session.query(AIModelModel).filter(AIModelModel.group_id == self.group_id, AIModelModel.model_id == model).first()
        if row is not None and not row.supports_tools:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Model '{model}' is configured as not supporting tools. Choose a tool-capable model.",
            )

    def _max_output_tokens(self) -> int | None:
        """Per-request output-token cap: the workspace's `max_tokens_per_request`, else the app default."""
        from marvin.services.ai.budget import max_output_tokens

        return max_output_tokens(self.session, self.group_id)

    def _validate_model_capabilities(self, operation, model: str) -> None:
        """Reject the call up front if the operation needs a capability the model lacks (§7).

        ``ai_models`` rows are the capability source of truth. When no row exists for the
        model (platform credential mode or an ad-hoc override) we cannot assert incompatibility,
        so the call is allowed through. Extend with further capability flags (e.g. tools) as
        operations declare them.
        """
        if not getattr(operation, "requires_vision", False):
            return
        if not self._model_sees_images(model):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Operation '{operation.slug}' requires a vision-capable model; '{model}' does not support vision.",
            )

    def _model_sees_images(self, model: str) -> bool:
        """False only when the model's `ai_models` row says it has no vision; no row → assume it can."""
        from marvin.db.models.groups.ai_providers import AIModelModel

        row = self.session.query(AIModelModel).filter_by(group_id=self.group_id, model_id=model).first()
        return not (row and not row.supports_vision)

    def _default_model(self) -> str | None:
        from marvin.services.ai.factory import default_model

        return default_model(self.session, self.group_id)
