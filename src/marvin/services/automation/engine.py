"""Run a workspace's Flavor B automations for one event.

The listener normalizes an :class:`Event` into a small ``event_ctx`` dict and calls
:func:`run_automations_for_event`. The engine loads the group's enabled automations, builds the
match context (event + the referenced entry), evaluates trigger + conditions, and runs each matching
automation's action pipeline in order — threading ``$previous`` between steps.

Actions dispatch through the action-executor registry (`actions.run_action`) — one executor per
step `kind` (`actions/`). The dispatcher is injected (default = the registry) so
the engine is unit-testable without real executors.

This module decides which workflows run and on what. The rest of a run lives beside it: ``run_context`` (what a run
can read), ``pipeline`` (the steps), ``resume`` (retry, approval, wait), ``announce`` (the run's own events),
``entry_turn``, ``chain_guard`` and ``run_limits``. Their names are still importable from here.
"""

from collections.abc import Callable
from typing import Any
from uuid import uuid4

from marvin.core.acting import acting_for
from marvin.core.root_logger import get_logger
from marvin.services.event_bus_service.correlation import correlation_scope, current_correlation_id

from .actions import AutomationActionError
from .actions import run_action as _registry_run_action
from .announce import (
    _announce,
    _announce_cancelled,  # noqa: F401 — re-exported
    _announce_start,
)
from .authz import resolve_authorizer_role
from .chain_guard import (
    MAX_REACTION_DEPTH,  # noqa: F401 — re-exported
    _own_chain_workflows,
    _run_key,
    _running,
    _running_scope,
)
from .entry_turn import TURN_LEASE_SECONDS, TURN_POLL_SECONDS, TURN_WAIT_SECONDS, _entry_turn, _take_turn  # noqa: F401 — re-exported
from .matcher import explain, matches
from .pipeline import (  # noqa: F401 — re-exported
    _error_mode,
    _ms_since,
    _run_on_failure,
    _run_pipeline,
    _run_status,
    _step_integration_slug,
    _StepRunner,
)
from .recorder import CollectingRecorder, NullRecorder
from .resume import (  # noqa: F401 — re-exported
    _approval_facts,
    _parked_step,
    _resume_turn,
    _run_retry_turn,
    resume_after_approval,
    resume_after_wait,
    resumed_context,
    run_retry,
)
from .run_context import (  # noqa: F401 — re-exported
    ENTRY_DATES,
    TEMPLATE_NAMESPACES,
    _entry_context,
    _entry_page_url,
    _featured_image_url,
    _form_submission_context,
    _item_collections,
    _item_context,
    _item_contexts,
    _member_context,
    _read_variables,
    _site_context,
    _target_context,
    _utc_iso,
    _Variables,
    _variables_context,
    manual_context,
    match_context,
    target_entry_context,
    target_row_context,
)
from .run_limits import (  # noqa: F401 — re-exported
    DEFAULT_APPROVAL_HOURS,
    MAX_ACTIONS,
    MAX_ACTIONS_CAP,
    _prefs_value,
    _whole,
    approval_default_hours,
    workflow_max_steps,
)
from .summary import run_handled

_log = get_logger(__name__)


def run_automations_for_event(
    session,
    group_id,
    event_ctx: dict,
    *,
    logger=None,
    run_action: Callable = _registry_run_action,
    recorder=None,
    dry_run: bool = False,
) -> int:
    """Run every enabled automation matching this event. Returns how many ran (best-effort).

    ``event_ctx`` = ``{"event_type", "entry_id"?, "user_id"?, "reaction_depth"?}``. A single automation
    failing (bad action, provider error) is logged and skipped — never raised, so it can't break
    event dispatch. ``reaction_depth`` is threaded into the context so re-emitting executors bound the
    chain (the listener already refuses past MAX_REACTION_DEPTH).

    ``dry_run=True`` resolves each matching automation's actions without executing them and fires no
    ``automation_ran`` event (used to preview what an event *would* trigger).
    """
    from marvin.db.models.groups.automations import WorkspaceAutomationModel
    from marvin.services.events.event_catalog import aliases_of

    recorder = recorder or NullRecorder()
    # Only the workflows listening to this event (`trigger_event`); `_trigger_matches` below still
    # decides the rest (an incoming-webhook slug, a chained/on-error target).
    event_type = event_ctx.get("event_type")
    automations = (
        session.query(WorkspaceAutomationModel)
        .filter(
            WorkspaceAutomationModel.group_id == group_id,
            WorkspaceAutomationModel.enabled.is_(True),
            # an old name a row still holds (stored before the alias migration) counts as the event
            WorkspaceAutomationModel.trigger_event.in_([event_type, *aliases_of(event_type)]),
        )
        .order_by(WorkspaceAutomationModel.created_at, WorkspaceAutomationModel.id)  # the same order every time
        .all()
        if event_type
        else []
    )
    if not automations:
        return 0

    context = match_context(session, group_id, event_ctx)
    depth = context["depth"]

    user_id = event_ctx.get("user_id")
    ran = 0
    # Open the triggering event's chain (or mint one) so every automation that reacts, and everything
    # they re-emit, threads under one correlation id.
    running = _running.get() | _own_chain_workflows(event_ctx)
    with correlation_scope(event_ctx.get("correlation_id")), acting_for(event_ctx.get("app_account_id")):
        for automation in automations:
            if _run_key(automation) in running:
                continue  # the event comes from this automation's own run (or a reaction to it)
            trig = automation.trigger or {}
            if not _trigger_matches(trig, event_ctx):
                continue
            with _running_scope(automation):
                ran_this, ok, run_id = _run_targets(
                    session,
                    group_id,
                    automation,
                    context,
                    user_id=user_id,
                    authorizer_role=resolve_authorizer_role(session, group_id, getattr(automation, "created_by", None)),
                    logger=logger,
                    run_action=run_action,
                    gate_conditions=True,
                    recorder=recorder,
                    dry_run=dry_run,
                    trigger_kind=trig.get("type", "event"),
                )
                if (ran_this or not ok) and not dry_run:  # not ok with nothing run: the target query failed
                    _announce(session, group_id, automation, ok, depth, user_id, context, run_id=run_id)
            if ran_this:
                ran += 1

    return ran


def _run_targets(
    session,
    group_id,
    automation,
    base_context: dict,
    *,
    user_id,
    authorizer_role,
    logger,
    run_action,
    gate_conditions: bool,
    recorder,
    dry_run: bool = False,
    trigger_kind: str | None = None,
) -> tuple[int, bool, Any]:
    """Run the automation's pipeline over its target set (the `target` selector) — or, with no
    target, over the single trigger context — recording the run + each step.

    Returns ``(ran_count, all_ok, run_id)``; ``run_id`` is the execution row's id (a fresh one when
    the recorder keeps none), the id `automation_started` and the closing ran/failed event share.
    With a `target`, conditions are always applied as the WHERE over the resolved set. With no
    target, `gate_conditions` decides (events gate; a manual Run does not). Capped by the selector —
    a matched set larger than the cap is truncated and logged.
    """
    defn = automation.definition or {}
    conditions = defn.get("conditions")
    target = defn.get("target")
    trigger_type = automation.trigger_type or "event"

    base_context.pop("_error", None)  # an earlier workflow matched by the same event is not this run's failure
    if target:
        from .selector import entity_ref, resolve_target_entities, target_entity

        kind = target_entity(target)
        try:
            entities, total = resolve_target_entities(session, group_id, target, base_context)
        except Exception as e:
            if logger:
                logger.warning("automation '%s' target query failed: %s", automation.slug, e)
            # A run that could not choose its targets failed: recorded and announced, never "ran, no steps".
            base_context["_error"] = f"target query failed: {e}"
            base_context["_step_log"] = []
            exec_id = recorder.start(
                automation, trigger_type, targets_matched=0, capped=False, user_id=user_id, correlation_id=current_correlation_id.get()
            )
            recorder.finish(exec_id, status="failed", error=base_context["_error"], targets_run=0, steps_ok=0, steps_failed=0)
            return 0, False, exec_id or uuid4()
        capped = total > len(entities)
        if logger and capped:
            logger.warning(
                "automation '%s' target matched %d entities; acting on the first %d (cap)",
                automation.slug,
                total,
                len(entities),
            )
        pairs: list[tuple[dict, Any]] = [
            (_target_context(base_context, kind, target_row_context(session, group_id, kind, ent)), entity_ref(ent, kind)) for ent in entities
        ]
        gate = True  # a target's conditions are its WHERE clause — always applied
    else:
        # Non-target: single context. If gated and conditions fail, it's a non-run — don't record.
        if gate_conditions and not matches(conditions, base_context):
            return 0, True, None
        pairs = [(base_context, base_context.get("entry"))]
        total, capped, gate = 1, False, gate_conditions

    exec_id = recorder.start(
        automation,
        trigger_type,
        targets_matched=total,
        capped=capped,
        user_id=user_id,
        correlation_id=current_correlation_id.get(),
    )
    run_id = exec_id or uuid4()

    # Every per-target context is built before any step runs, so gating up front picks the same rows
    # as gating one by one — and tells the "running" announcement how many entries the run acts on.
    runnable = [(i, ctx, ref) for i, (ctx, ref) in enumerate(pairs) if not gate or matches(conditions, ctx)]
    if runnable and not dry_run:
        _announce_start(
            group_id,
            automation,
            run_id,
            trigger_kind or trigger_type,
            target_count=len(runnable) if target else None,
            depth=int(base_context.get("depth", 0)),
            user_id=user_id,
            context=base_context,
        )

    ran, ok_all, steps_ok, steps_failed, parked = 0, True, 0, 0, 0
    # What each step did, across every target — the run's automation_ran / automation_failed names them.
    step_log: list[dict] = []
    base_context["_step_log"] = step_log
    for target_index, ctx, ref in runnable:
        entry_id = (ctx.get("entry") or {}).get("id")
        with _entry_turn(session, automation, entry_id, dry_run=dry_run, logger=logger) as waited:
            if waited:  # another run of this workflow had the entry: act on it as it is now, if it still matches
                fresh = _entry_context(session, group_id, entry_id)
                if fresh is None or (gate and not matches(conditions, {**ctx, "entry": fresh})):
                    if logger:
                        logger.info("workflow '%s': entry %s no longer matches after another run of it; skipped", automation.slug, entry_id)
                    continue
                ctx["entry"] = fresh
            ok, s_ok, s_failed = _run_pipeline(
                session,
                group_id,
                automation,
                ctx,
                user_id=user_id,
                authorizer_role=authorizer_role,
                logger=logger,
                run_action=run_action,
                recorder=recorder,
                exec_id=exec_id,
                target_index=target_index,
                target_ref=ref,
                dry_run=dry_run,
                step_log=step_log,
                gated=gate,
                trigger_kind=trigger_kind or trigger_type,
            )
        if not ok and ctx is not base_context:
            base_context.setdefault("_error", ctx.get("_error"))  # the run reports its first failing target's error
        ok_all = ok_all and ok
        steps_ok += s_ok
        steps_failed += s_failed
        parked += int(ctx.pop("_parked", 0) or 0)
        ran += 1

    status = _run_status(ok_all, steps_ok, parked)
    recorder.finish(
        exec_id,
        status=status,
        error=base_context.get("_error"),
        targets_run=ran,
        steps_ok=steps_ok,
        steps_failed=steps_failed,
        handled=not ok_all and run_handled(step_log),
    )
    return ran, ok_all, run_id


def _trigger_matches(trig: dict, event_ctx: dict) -> bool:
    """Does this event fire this trigger? Event triggers match by event name; chained/on-error
    triggers match the automation lifecycle events (optionally targeting a specific automation)."""
    ttype = trig.get("type", "event")
    etype = event_ctx.get("event_type")
    if ttype == "event":
        return trig.get("event") == etype
    if ttype == "incoming_webhook":
        # Fire on an incoming_webhook event; an empty/"any" target matches any webhook, else the slug.
        if etype != "incoming_webhook":
            return False
        target = trig.get("webhook")
        return not target or target == "any" or target == event_ctx.get("webhook_slug")
    if ttype == "chained":
        return etype == "automation_ran" and _target_ok(trig, event_ctx)
    if ttype == "on_error":
        return etype == "automation_failed" and _target_ok(trig, event_ctx)
    return False  # manual / schedule — not event-driven


def _target_ok(trig: dict, event_ctx: dict) -> bool:
    """chained/on-error may target a specific source automation (by slug or id); empty/"any" = all."""
    target = trig.get("automation")
    if not target or target == "any":
        return True
    return target in (event_ctx.get("automation_slug"), event_ctx.get("automation_id"))


def run_automation_now(
    session,
    group_id,
    automation,
    *,
    user_id=None,
    logger=None,
    run_action: Callable = _registry_run_action,
    recorder=None,
    dry_run: bool = False,
    trigger_kind: str = "manual",
    inputs: dict | None = None,
) -> dict:
    """Run one automation on demand (the Manual trigger / Run button) — skips the trigger + condition
    gates (the human explicitly asked for it). No event, so `$event.*` resolves to None; best for
    automations whose steps don't need a specific entry (webhook, handler, reindex, …).
    ``trigger_kind`` says who asked (manual, schedule, chat) on the run's lifecycle events.

    ``inputs`` are a manual trigger's run inputs (services/automation/inputs.py), checked against its declarations
    (RunInputError says what's wrong) and bound as ``${input.<name>}``; an entry input binds ``entry`` like an event's.

    ``dry_run=True`` evaluates the target + conditions and resolves each action's inputs but executes
    nothing (no AI call, no mutation, no webhook POST). It records nothing to the execution history and
    fires no ``automation_ran`` event; instead it returns ``plan`` — the resolved per-step preview.
    """
    context = manual_context(session, group_id, automation, inputs, user_id=user_id, dry_run=dry_run)
    # A dry run captures the resolved plan in memory and persists nothing; a real run uses the caller's
    # recorder (or none).
    dry_recorder = CollectingRecorder() if dry_run else None
    # A manual run roots a fresh chain (no triggering event) so its execution + any re-emitted events
    # share one correlation id.
    with correlation_scope(), _running_scope(automation):
        # Manual run skips conditions when acting on the single (implicit) context — the human asked
        # for it. But when a `target` selects a set, its conditions are the WHERE over that set and
        # DO apply.
        ran, ok, run_id = _run_targets(
            session,
            group_id,
            automation,
            context,
            user_id=user_id,
            authorizer_role=resolve_authorizer_role(session, group_id, getattr(automation, "created_by", None)),
            logger=logger,
            run_action=run_action,
            gate_conditions=False,
            recorder=dry_recorder or recorder or NullRecorder(),
            dry_run=dry_run,
            trigger_kind=trigger_kind,
        )
        if dry_run:
            assert dry_recorder is not None  # set whenever dry_run is True
            return {"ok": ok, "ran": ran, "dry_run": True, "plan": dry_recorder.plan}
        _announce(session, group_id, automation, ok, 0, user_id, context, run_id=run_id)
        return {"ok": ok, "ran": ran, "result": context.get("previous", {})}


def dry_run_for_event(
    session,
    group_id,
    automation,
    event_ctx: dict,
    *,
    logger=None,
    run_action: Callable = _registry_run_action,
) -> dict:
    """Preview what one automation would do for one event, without doing it.

    ``event_ctx`` is the `event` the listener would build (see :mod:`.context`) — a logged event
    replayed, or one synthesized for an entry. The match context is built exactly as the event path
    builds it, and the result reports the trigger match, every condition with the values it compared,
    and ``would_fire``. Steps are resolved against that context even when a gate fails, so the plan
    still shows what a run *would* send. With a `target`, conditions are the per-row WHERE (as on a
    real run), so ``conditions`` is empty and ``would_fire`` means "a row matched".

    Executes nothing, records nothing, fires no events.
    """
    defn = automation.definition or {}
    trig = automation.trigger or {}
    conditions = defn.get("conditions")
    has_target = bool(defn.get("target"))
    context = match_context(session, group_id, event_ctx)
    trigger_matched = _trigger_matches(trig, event_ctx)
    checks = [] if has_target else explain(conditions, context)
    conditions_pass = True if has_target else matches(conditions, context)

    recorder = CollectingRecorder()
    with correlation_scope():
        ran, ok, _ = _run_targets(
            session,
            group_id,
            automation,
            context,
            user_id=event_ctx.get("user_id"),
            authorizer_role=resolve_authorizer_role(session, group_id, getattr(automation, "created_by", None)),
            logger=logger,
            run_action=run_action,
            gate_conditions=False,
            recorder=recorder,
            dry_run=True,
            trigger_kind=trig.get("type", "event"),
        )
    return {
        "ok": ok,
        "ran": ran,
        "dry_run": True,
        "plan": recorder.plan,
        "trigger_matched": trigger_matched,
        "conditions": checks,
        "conditions_pass": conditions_pass,
        "would_fire": trigger_matched and (ran > 0 if has_target else conditions_pass),
    }


def run_step_once(
    session,
    group_id,
    automation,
    step_index: int,
    context: dict,
    *,
    user_id=None,
    logger=None,
    run_action: Callable = _registry_run_action,
) -> AutomationActionError | None:
    """Run one step of an automation on its own, in the context the caller built, under the workflow author's authority; returns
    the step's error, or None when it ran. Nothing is recorded in the workflow's run history and the provider's error policy doesn't
    schedule retries or reviews (only the connection-level notify applies): the caller owns what the step leaves behind. This is
    how Settings › Automation › Results repeats a hand-off (services/automation_results.py: retry)."""
    actions = (automation.definition or {}).get("actions") or []
    context["previous"], context["steps"] = {}, {}
    step = _StepRunner(
        session=session,
        group_id=group_id,
        automation=automation,
        context=context,
        user_id=user_id,
        authorizer_role=resolve_authorizer_role(session, group_id, getattr(automation, "created_by", None)),
        logger=logger,
        run_action=run_action,
        recorder=NullRecorder(),
        exec_id=None,
        target_index=0,
        target_ref=None,
        dry_run=False,
        step_log=None,
        error_mode="connection",
    )
    return step.run(actions[step_index], step_index)
