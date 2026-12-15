"""Loop guards: how deep a chain of workflows may go, and which workflows are already running in it."""

from contextlib import contextmanager

from marvin.services.event_bus_service.correlation import workflows_running

MAX_REACTION_DEPTH = 3  # how many automation/emit_event hops a single chain may span before we stop

# The automations whose runs are on the current call stack: one reaction chain. What a run does — an
# entry step's entry_updated, an emit_event, its own automation_ran — is dispatched synchronously inside
# it, so an automation that finds its own id here would be reacting to its own work (or to a reaction
# to it): it sits that event out. Other automations react as usual, and a later, independent event
# (dispatched outside the run) triggers it again.
_running = workflows_running


def _run_key(automation) -> str:
    return str(getattr(automation, "id", None) or getattr(automation, "slug", ""))


def _own_chain_workflows(event_ctx) -> set[str]:
    """The workflows an operational event (a failed webhook delivery, a budget crossing, a connection needing
    attention, a failed scheduled task) must not wake because their own work caused it. Normally that is the `_running`
    guard: what a run does is dispatched inside it. This covers the cause that runs after the run — a webhook
    delivery of an event the workflow sent — whose failure is announced with the workflows that sent that event
    (`caused_by_workflows`, read when it was dispatched). The event says who caused it; nothing is looked up, so the
    answer can't depend on which run has been recorded yet, or on which other workflows happened to run first in the
    chain. A failure nobody's workflow caused names none and wakes every workflow that answers it."""
    from marvin.services.events.event_catalog import OPERATIONAL_EVENT_TYPES

    if event_ctx.get("event_type") not in OPERATIONAL_EVENT_TYPES:
        return set()
    return {str(key) for key in event_ctx.get("caused_by_workflows") or ()}


@contextmanager
def _running_scope(automation):
    token = _running.set(_running.get() | {_run_key(automation)})
    try:
        yield
    finally:
        _running.reset(token)
