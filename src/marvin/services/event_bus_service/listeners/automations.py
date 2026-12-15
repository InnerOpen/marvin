"""Runs the workspace's workflows on their trigger events."""

from pydantic import UUID4

from marvin.services.event_bus_service.event_types import Event

from .base import EventListenerBase, _platform_event


class AutomationReactionListener(EventListenerBase):
    """Flavor B: run the workspace's *user-configured* automations for a triggering event.

    Where the reaction listeners above are hardcoded (Flavor A — developer-defined), this one loads
    data-defined automations (`WorkspaceAutomationModel`) and runs their `event → conditions →
    actions` pipelines via the automation engine. Best-effort: any failure is logged and swallowed,
    so an automation can never break event dispatch.

    Loop-guard: an automation's `emit_event`/write-back re-dispatches at `reaction_depth + 1`; we
    refuse to react once depth reaches `MAX_REACTION_DEPTH`, so data-defined chains stay finite.
    """

    # Automation lifecycle events drive the chained / on-error trigger types (not the event dropdown).
    _AUTOMATION_EVENT_NAMES = ("automation_ran", "automation_failed")

    def __init__(self, group_id: UUID4) -> None:
        from ..publisher import ConsolePublisher  # We act on the event; we don't publish through it.

        super().__init__(group_id, ConsolePublisher())

    def get_subscribers(self, event: Event) -> list[str]:
        from marvin.schemas.group.custom_events import PREFIX as CUSTOM_PREFIX
        from marvin.services.automation.engine import MAX_REACTION_DEPTH
        from marvin.services.events.event_catalog import TRIGGERABLE_EVENT_TYPES

        if getattr(event, "reaction_depth", 0) >= MAX_REACTION_DEPTH:
            return []  # loop-guard: a chain has gone deep enough — stop reacting
        if _platform_event(event):
            return []  # none is triggerable today; a workflow is a workspace's, so it never may be
        name = event.event_type.name
        # a custom event is the workspace's own: only a registered one is ever sent (the Emit event step looks it up)
        if name in TRIGGERABLE_EVENT_TYPES or name.startswith(CUSTOM_PREFIX) or name == "incoming_webhook" or name in self._AUTOMATION_EVENT_NAMES:
            return ["automation"]
        return []

    def publish_to_subscribers(self, event: Event, subscribers: list[str]) -> None:
        from marvin.services.automation.context import event_context_from_event
        from marvin.services.automation.engine import run_automations_for_event
        from marvin.services.automation.recorder import ExecutionRecorder

        # The event's document_data flattened into `$event.*` (see automation.context) — the same
        # builder a workflow dry run replays a logged event through.
        event_ctx = event_context_from_event(event)
        with self.ensure_session() as session:
            try:
                ran = run_automations_for_event(
                    session,
                    self.group_id,
                    event_ctx,
                    logger=self.logger,
                    recorder=ExecutionRecorder(session, self.group_id),
                )
            except Exception as e:
                session.rollback()
                self.logger.warning(f"AutomationReactionListener: engine error: {e}")
                return
        if ran:
            self.logger.info(f"Ran {ran} automation(s) for {event.event_type.name}")
