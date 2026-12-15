"""The events the AI run paths send."""

from marvin.services.ai.agents import ROUTER_SLUG
from marvin.services.ai.entry_events import emit_entry_event


class RunEvents:
    """The events a run, a reindex or a budget limit sends."""

    def _emit_approval_event(
        self,
        event_type,
        thread,
        execution,
        calls: list[dict],
        decisions: dict | None = None,
        *,
        surface: str | None = None,
        reason: str | None = None,
    ) -> None:
        """Dispatch approval_requested / approval_granted / approval_rejected for a parked agent run —
        always on the root conversation, `calls` flattened (a specialist's carry `via`)."""
        from marvin.services.ai.parked_runs import approval_event_data, approval_message

        decided = getattr(event_type, "name", "") != "approval_requested"
        try:
            self.event_bus.dispatch(
                integration_id="ai_operations",
                group_id=self.group_id,
                event_type=event_type,
                document_data=approval_event_data(
                    thread,
                    execution,
                    calls,
                    decisions,
                    workspace_name=self.group.name if self.group else None,
                    decided_by=self.user.id if (decided and reason != "expired" and self.user) else None,
                    surface=surface,
                    reason=reason,
                ),
                message=approval_message(event_type, self._agent_display_name(thread.agent_slug), calls, reason),
                user_id=self.user.id if self.user else None,
                entity_id=thread.id,
                entity_type="ai_thread",
            )
        except Exception as e:
            self.logger.error(f"Failed to dispatch agent approval event: {e}", exc_info=True)

    def _agent_display_name(self, slug: str) -> str:
        """An agent's name for a message line; the system router goes by the workspace's assistant name."""
        try:
            from marvin.services.ai.agents import resolve_agent

            spec = resolve_agent(self.session, self.group_id, slug)
            if spec is None:
                return slug
            return self._persona()[0] if spec.is_system and spec.slug == ROUTER_SLUG else spec.name
        except Exception:  # noqa: BLE001 — a label, never worth failing an event over
            return slug

    def _emit_entry_updated(self, entry) -> None:
        """Dispatch entry_updated after an AI write-back so reactions fire (re-embed, smart collections)."""
        emit_entry_event(
            self.event_bus,
            self.session,
            entry,
            group_id=self.group_id,
            user_id=self.user.id if self.user else None,
            message=f"Entry '{entry.title}' updated by AI write-back",
        )

    # ── Event emission ─────────────────────────────────────────────────

    def _emit_entry_created(self, entry, entry_type) -> None:
        """Dispatch entry_created for a composed entry (compose writes through the repository, not the entries controller)."""
        emit_entry_event(
            self.event_bus,
            self.session,
            entry,
            group_id=self.group_id,
            user_id=self.user.id if self.user else None,
            message=f"Entry '{entry.title}' composed",
            created=True,
            type_slug=getattr(entry_type, "slug", None),
        )

    def _emit_ai_event(self, execution, status: str, error_message: str | None) -> None:
        """Dispatch ai_operation_executed / ai_operation_failed to the event bus."""
        from marvin.services.event_bus_service.event_types import EventAIOperationData, EventTypes

        try:
            self.event_bus.dispatch(
                integration_id="ai_operations",
                group_id=self.group_id,
                event_type=EventTypes.ai_operation_executed if status == "completed" else EventTypes.ai_operation_failed,
                document_data=EventAIOperationData(
                    operation_slug=execution.operation_slug,
                    provider_type=execution.provider_type,
                    model_id=execution.model_id,
                    status=status,
                    execution_id=execution.id,
                    entity_type=execution.entity_type,
                    entity_id=execution.entity_id,
                    total_tokens=execution.total_tokens,
                    estimated_cost_usd=execution.estimated_cost_usd,
                    error_message=error_message,
                    workspace_id=self.group_id,
                    workspace_name=self.group.name if self.group else None,
                ),
                message=f"AI operation '{execution.operation_slug}' {status}",
                user_id=self.user.id if self.user else None,
                # About what it acted on; an operation with no target (a chat answer) is about its run.
                entity_id=execution.entity_id or execution.id,
                entity_type=execution.entity_type if execution.entity_id else "ai_execution",
            )
        except Exception as e:
            self.logger.error(f"Failed to dispatch ai operation event: {e}", exc_info=True)

    def _emit_reindex_event(self, model: str, entities: int, chunks: int) -> None:
        """Dispatch ai_embeddings_reindexed to the event bus."""
        from marvin.services.event_bus_service.event_types import EventAIEmbeddingsData, EventTypes

        try:
            self.event_bus.dispatch(
                integration_id="ai_operations",
                group_id=self.group_id,
                event_type=EventTypes.ai_embeddings_reindexed,
                document_data=EventAIEmbeddingsData(
                    model_id=model,
                    entities_indexed=entities,
                    chunks_indexed=chunks,
                    workspace_id=self.group_id,
                    workspace_name=self.group.name if self.group else None,
                ),
                message=f"Reindexed {entities} entities ({chunks} chunks)",
                user_id=self.user.id if self.user else None,
            )
        except Exception as e:
            self.logger.error(f"Failed to dispatch ai_embeddings_reindexed event: {e}", exc_info=True)

    def _emit_budget_thresholds(self, execution) -> None:
        """Emit budget threshold/exceeded events on the call that crosses the line (once)."""
        from marvin.services.ai.budget import crossing_after
        from marvin.services.event_bus_service.event_types import EventTypes

        crossing = crossing_after(self.session, self.group_id, execution.estimated_cost_usd)
        if crossing:
            event = EventTypes.ai_budget_exceeded if crossing.exceeded else EventTypes.ai_budget_threshold_reached
            self._emit_budget_event(event, "monthly_cost", crossing.spent, crossing.limit, crossing.percent, crossing.detail)

    def _maybe_emit_quota(self, execution, error: str) -> None:
        """Emit ai_provider_quota_exceeded when a provider rejects the call for lack of quota/credits."""
        low = error.lower()
        if "insufficient_quota" in low or "quota" in low or "insufficient" in low or "429" in low:
            from marvin.services.event_bus_service.event_types import EventTypes

            self._emit_budget_event(
                EventTypes.ai_provider_quota_exceeded,
                "provider_quota",
                None,
                None,
                None,
                error[:300],
                provider_type=execution.provider_type,
                operation_slug=execution.operation_slug,
            )

    def _emit_budget_event(
        self, event_type, reason: str, current, limit, percent, detail: str, provider_type: str | None = None, operation_slug: str | None = None
    ) -> None:
        from marvin.services.event_bus_service.event_types import EventAIBudgetData

        try:
            self.event_bus.dispatch(
                integration_id="ai_operations",
                group_id=self.group_id,
                event_type=event_type,
                document_data=EventAIBudgetData(
                    reason=reason,
                    current_value=current,
                    limit_value=limit,
                    percent=percent,
                    provider_type=provider_type,
                    operation_slug=operation_slug,
                    detail=detail,
                    workspace_id=self.group_id,
                    workspace_name=self.group.name if self.group else None,
                ),
                message=detail or f"AI {reason} event",
                user_id=self.user.id if self.user else None,
            )
        except Exception as e:
            self.logger.error(f"Failed to dispatch AI budget event: {e}", exc_info=True)
