"""The events a workflow run sends about itself: started, finished or failed, and cancelled."""

from marvin.core.root_logger import get_logger

from .summary import collapse, failed_step, handlings, run_handled, run_message, step_summary, trigger_ref

_log = get_logger("marvin.services.automation.engine")  # the engine's log name, whichever of its modules speaks


def _announce(session, group_id, automation, ok: bool, depth: int, user_id, context: dict, *, run_id=None, retry_attempt: int | None = None) -> None:
    """Emit automation_ran / automation_failed so chained + on-error triggers can react.

    The event is about the workflow; it names what triggered the run (``trigger_entity_*``) and, in
    its message and ``steps``, what each step did. Dispatched at reaction_depth+1 so chains stay
    bounded (the listener refuses past MAX_REACTION_DEPTH). Best-effort — never breaks the run.
    """
    from marvin.services.event_bus_service.event_bus_service import EventBusService
    from marvin.services.event_bus_service.event_types import EventAutomationData, EventTypes

    event_type = EventTypes.automation_ran if ok else EventTypes.automation_failed
    try:
        step_log = context.get("_step_log") or []
        steps = collapse(step_log)
        failed = failed_step(steps)
        EventBusService(bg_tasks=None).dispatch(
            integration_id="automation",
            group_id=group_id,
            event_type=event_type,
            document_data=EventAutomationData(
                automation_id=automation.id,
                automation_slug=automation.slug,
                automation_name=getattr(automation, "name", None),
                execution_id=run_id,
                ok=ok,
                error=None if ok else context.get("_error") or (failed or {}).get("error"),
                workspace_id=group_id,
                steps=steps,
                handled=not ok and run_handled(step_log),
                handling=handlings(step_log),
                retry_attempt=retry_attempt,
                **trigger_ref(context),
            ),
            message=run_message(automation.slug, ok, steps, retry_attempt=retry_attempt),
            user_id=user_id,
            entity_id=automation.id,
            entity_type="automation",
            reaction_depth=depth + 1,
        )
    except Exception:
        _log.warning("could not announce the workflow's run; chained and on-error workflows will not see it", exc_info=True)


def _announce_start(group_id, automation, run_id, trigger: str, *, target_count: int | None, depth: int, user_id, context: dict) -> None:
    """Emit automation_started so the admin sees a run in progress; its ran/failed event carries the same run id.

    Nothing reacts to it (it isn't a workflow trigger), but it goes out at depth+1 like the other
    lifecycle events. Best-effort — never breaks the run.
    """
    from marvin.services.event_bus_service.event_bus_service import EventBusService
    from marvin.services.event_bus_service.event_types import EventAutomationData, EventTypes

    try:
        EventBusService(bg_tasks=None).dispatch(
            integration_id="automation",
            group_id=group_id,
            event_type=EventTypes.automation_started,
            document_data=EventAutomationData(
                automation_id=automation.id,
                automation_slug=automation.slug,
                automation_name=getattr(automation, "name", None),
                execution_id=run_id,
                trigger=trigger,
                target_count=target_count,
                workspace_id=group_id,
                **trigger_ref(context),
            ),
            message=f"Automation '{automation.slug}' started",
            user_id=user_id,
            entity_id=automation.id,
            entity_type="automation",
            reaction_depth=depth + 1,
        )
    except Exception:
        _log.warning("could not announce the workflow's start", exc_info=True)


def _announce_cancelled(session, row, automation, why: str) -> None:
    """A wait that couldn't go on: ``automation_failed`` (its message says why), so an admin alert or an on_error
    workflow can react — nobody should find out from the Runs list alone."""
    if automation is None:
        return
    snap = row.snapshot or {}
    event = dict(snap.get("event") or {})
    step = {"kind": "wait", "id": row.step_id}
    log = [{**step_summary(session, step, error=why), "outcome": "cancelled"}]
    context = {"event": event, "entry": snap.get("entry") or {}, "_error": why, "_step_log": log}
    depth = int(event.get("reaction_depth", 0) or 0)
    _announce(session, row.group_id, automation, False, depth, event.get("user_id"), context, run_id=row.execution_id)
