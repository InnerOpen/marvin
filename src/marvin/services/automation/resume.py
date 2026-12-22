"""Carry a run on: an automatic retry, a decided approval, or a finished wait."""

from collections.abc import Callable
from uuid import uuid4

from marvin.core.acting import acting_for
from marvin.services.event_bus_service.correlation import correlation_scope, current_correlation_id

from .actions import run_action as _registry_run_action
from .announce import _announce, _announce_cancelled
from .authz import resolve_authorizer_role
from .chain_guard import _running_scope
from .entry_turn import _entry_turn
from .matcher import matches
from .pipeline import _run_pipeline, _run_status
from .recorder import NullRecorder
from .run_context import _entry_context, _item_contexts, _site_context, _variables_context
from .run_limits import MAX_ACTIONS_CAP, workflow_max_steps
from .summary import run_handled


def run_retry(
    session,
    group_id,
    row,
    *,
    logger=None,
    run_action: Callable = _registry_run_action,
    recorder=None,
) -> str:
    """Run one claimed integration retry (an ``integration_retries`` row): rebuild the run from its
    snapshot and the entry as it is *now*, re-check the workflow's conditions, and resume the pipeline
    at the failed step — the steps before it never run again. Returns the outcome: ``superseded``
    (the workflow or step is gone or changed, or the entry no longer matches), ``waiting`` (the
    workflow is disabled: the retry waits for it), ``succeeded`` or ``failed`` (the policy decided
    what happens next — another retry, or its `then`). A deleted entry is retried from the snapshot.

    Recorded as its own run pointing back at the run it retries (``retry_of_id``) and announced like
    any run, so chained / on-error workflows see the outcome."""
    from marvin.db.models.groups.automations import WorkspaceAutomationModel
    from marvin.services.integrations import errors

    recorder = recorder or NullRecorder()
    automation = session.get(WorkspaceAutomationModel, row.automation_id)
    if automation is None or automation.group_id != group_id:
        errors.finish_retry(session, row, "superseded", "the workflow was deleted")
        return "superseded"
    if not automation.enabled:  # paused, not cancelled: it waits until the workflow is enabled again
        errors.release_retry(session, row)
        return "waiting"
    defn = automation.definition or {}
    actions = (defn.get("actions") or [])[: workflow_max_steps(session, group_id)]
    failed = actions[row.step_index] if row.step_index < len(actions) else {}
    # A step naming a capability (notify) has no action key of its own: the one it ran is the retry's.
    named = failed.get("action") or (row.action if failed.get("capability") else None)
    slug = failed.get("integration")
    if isinstance(slug, str) and "${" in slug:  # a templated slug is resolved from the run's event: the retry re-resolves it
        slug = row.integration_slug
    if failed.get("kind") != "integration" or slug != row.integration_slug or named != row.action:
        errors.finish_retry(session, row, "superseded", "the workflow's steps changed since the failure")
        return "superseded"

    # Its turn on the entry first: a fresh run of the workflow on it may be under way (it re-reads the entry below).
    with _entry_turn(session, automation, row.entry_id, logger=logger):
        return _run_retry_turn(session, group_id, row, automation, defn, logger=logger, run_action=run_action, recorder=recorder)


def _run_retry_turn(session, group_id, row, automation, defn, *, logger, run_action, recorder) -> str:
    """run_retry, once it holds the entry's turn."""
    from marvin.db.models.groups.integration_errors import RETRY_LIVE
    from marvin.services.integrations import errors

    snap = row.snapshot or {}
    event = dict(snap.get("event") or {})
    context: dict = {
        "event": event,
        "previous": {},
        "depth": int(event.get("reaction_depth", 0) or 0),
        "site": _site_context(session, group_id),
        "vars": _variables_context(session, group_id),
    }
    if "input" in snap:  # a manual run's inputs
        context["input"] = snap["input"]
    # The entry as it is now — it may have changed since the failure. Once it is gone (or the run was
    # about its deletion) the snapshot's facts stand in: a retry that closes a listing must still run.
    entry_ctx = _entry_context(session, group_id, row.entry_id) if row.entry_id and event.get("event_type") != "entry_deleted" else None
    from_snapshot = entry_ctx is None and bool(row.entry_id)
    if entry_ctx is None:
        entry_ctx = snap.get("entry")
    if entry_ctx:
        context["entry"] = entry_ctx
        event["entry_id"] = entry_ctx.get("id") or event.get("entry_id")
    context.update(_item_contexts(session, group_id, event))
    # Retrying only makes sense while the entry still matches (an unpublished listing must not be
    # re-created). A manual run that skipped conditions skips them here too, and an entry that is gone
    # can't have changed — the conditions held when the run started.
    if not from_snapshot and (snap.get("gated", True) or defn.get("target")) and not matches(defn.get("conditions"), context):
        errors.finish_retry(session, row, "superseded", "the entry no longer matches the workflow's conditions")
        return "superseded"

    trigger_type = automation.trigger_type or "event"
    user_id = event.get("user_id")
    step_log: list[dict] = []
    context["_step_log"] = step_log
    context["_approved"] = bool(snap.get("approved"))  # approved before it failed: still approved on the retry
    if snap.get("approval") and context["_approved"]:
        context["_approval"] = snap["approval"]
    context["_retry"] = {
        "id": str(row.id),
        "step_index": row.step_index,
        "integration_id": str(row.integration_id) if row.integration_id else None,
        "action": row.action,
        "partial": row.partial,
        "seed": row.idempotency_seed,
    }
    attempt = row.attempt
    with correlation_scope(event.get("correlation_id")), acting_for(event.get("app_account_id")), _running_scope(automation):
        exec_id = recorder.start(
            automation,
            trigger_type,
            targets_matched=1,
            capped=False,
            user_id=user_id,
            correlation_id=current_correlation_id.get(),
            retry_of_id=row.last_execution_id or row.origin_execution_id,
        )
        ok, steps_ok, steps_failed = _run_pipeline(
            session,
            group_id,
            automation,
            context,
            user_id=user_id,
            authorizer_role=resolve_authorizer_role(session, group_id, getattr(automation, "created_by", None)),
            logger=logger,
            run_action=run_action,
            recorder=recorder,
            exec_id=exec_id,
            target_ref=snap.get("target_ref"),
            step_log=step_log,
            gated=bool(snap.get("gated", True)),
            trigger_kind=snap.get("trigger_kind"),
            start_at=row.step_index,
            resume_from=snap,
        )
        status = _run_status(ok, steps_ok, int(context.pop("_parked", 0) or 0))
        recorder.finish(
            exec_id,
            status=status,
            error=context.get("_error"),
            targets_run=1,
            steps_ok=steps_ok,
            steps_failed=steps_failed,
            handled=not ok and run_handled(step_log),
        )

        session.refresh(row)
        if row.status == "running":
            # The policy never saw this attempt: the step passed without settling the row (it can't, but be
            # safe), or the run failed before the provider was called (connection disabled, …).
            if ok:
                errors.finish_retry(session, row, "succeeded")
            else:
                errors.retry_failed_plainly(session, row, context.get("_error") or "the retry failed")
        # A chain announces its first failure (the original run) and how it ends — not every retry in
        # between that fails again and schedules the next.
        if ok or row.status not in RETRY_LIVE:
            _announce(session, group_id, automation, ok, context["depth"], user_id, context, run_id=exec_id or uuid4(), retry_attempt=attempt)
    return "succeeded" if row.status == "succeeded" else "failed"


def resume_after_approval(session, row, *, logger=None, run_action: Callable = _registry_run_action, recorder=None) -> str:
    """Go on with a run that waited at an approval step, now settled (services/automation/approvals.py): rebuild it
    from its snapshot and the entry as it is now, give the step its output (decision, who, note) and run the steps
    after it — a new run pointing back at the one that parked. Conditions aren't checked again: a person decided.
    Returns the run's status, or ``not resumed`` (the workflow is gone, switched off, or its approval step removed)."""
    from marvin.db.models.groups.automations import WorkspaceAutomationModel

    automation = session.get(WorkspaceAutomationModel, row.automation_id)
    parked = _parked_step(automation, row, "approval")
    if automation is None or not automation.enabled or parked is None:
        if logger:
            logger.info("approval %s settled %s; its workflow is gone, off or its step removed — nothing more runs", row.id, row.status)
        return "not resumed"
    index, step = parked
    from marvin.db.models.users.users import Users

    decider = session.get(Users, row.decided_by) if row.decided_by else None
    output = {
        "decision": row.status,
        "approved": row.status == "approved",
        "decided_by": str(row.decided_by) if row.decided_by else None,
        "decided_by_name": getattr(decider, "full_name", None) or getattr(decider, "username", None),
        "note": row.note,
        "approval_id": str(row.id),
    }
    if row.choices:  # an approval with choices: the one picked (None unless approved)
        output["choice"] = row.choice
        output["choice_index"] = row.choices.index(row.choice) if row.choice in row.choices else None
    from .approvals import field_output

    output.update(field_output(row))  # its boxes: `fields` as approved (else as asked), `edited`
    with _entry_turn(session, automation, row.entry_id, logger=logger):
        # An approved run may call integration actions that require approval (actions/integration.py) — only this one.
        user_id = row.decided_by or (row.snapshot or {}).get("event", {}).get("user_id")
        return _resume_turn(
            session,
            row,
            automation,
            step,
            output,
            approved=row.status == "approved",
            user_id=user_id,
            logger=logger,
            run_action=run_action,
            recorder=recorder,
            step_index=index,
            # A person's answer starts the loop guard's hop count again: each round of a loop through it waits on someone (a Redo
            # that a requeue workflow starts again is two workflows deep, and the second Redo was past the guard). An approval
            # nobody answered (expired) goes on at the depth it was asked at.
            fresh_chain=bool(row.decided_by) and row.status in ("approved", "denied", "stale"),
        )


def resume_after_wait(session, row, *, logger=None, run_action: Callable = _registry_run_action, recorder=None) -> str:
    """Go on with a run that waited at a Wait step, its time come (services/automation/waits.py): rebuilt from its
    snapshot and the entry as it is now, the steps after the Wait step *as the workflow is now* run in a new run
    pointing back at the one that parked — so an edit made while it waited applies. The step is found by its id (a
    step added or removed before it doesn't move it). A workflow switched off or its Wait step removed, or an entry
    gone to the Trash meanwhile, cancels it instead (``cancelled``), and ``automation_failed`` says so."""
    from marvin.db.models.groups.automations import WorkspaceAutomationModel
    from marvin.db.models.platform.entries import Entries

    from . import waits

    automation = session.get(WorkspaceAutomationModel, row.automation_id)
    parked = _parked_step(automation, row, "wait")
    why = None
    if automation is None or not automation.enabled:
        why = "the workflow was switched off while it waited"
    elif parked is None:
        why = "its Wait step was removed from the workflow while it waited"
    else:
        entry = session.get(Entries, row.entry_id) if row.entry_id else None
        if row.entry_id and (entry is None or entry.status == "trashed"):
            why = "its entry was deleted or moved to the Trash while it waited"
    if why:
        waits.cancel(session, row, why)
        _announce_cancelled(session, row, automation, why)
        return "cancelled"
    index, step = parked
    output = {"waited_until": row.resume_at.isoformat(), "resumed_at": waits.now().isoformat(), "wait_id": str(row.id)}
    with _entry_turn(session, automation, row.entry_id, logger=logger):
        user_id = (row.snapshot or {}).get("event", {}).get("user_id")
        return _resume_turn(
            session,
            row,
            automation,
            step,
            output,
            approved=bool((row.snapshot or {}).get("approved")),
            user_id=user_id,
            logger=logger,
            run_action=run_action,
            recorder=recorder,
            step_index=index,
        )


def _approval_facts(row, output: dict) -> dict:
    """The approval a resumed run goes on from, as what it makes records it: its id, who decided and when, and the boxes
    they changed."""
    facts = {
        "approval_id": str(row.id),
        "approved_by": output.get("decided_by"),
        "approved_by_name": output.get("decided_by_name"),
        "approved_at": row.decided_at.isoformat() if getattr(row, "decided_at", None) else None,
        # changed on this approval, or carried from a Redo with changes: either way not the workflow's own text
        "edited": list(output.get("edited") or []) + [f["name"] for f in getattr(row, "fields", None) or [] if f.get("carried")],
    }
    return {k: v for k, v in facts.items() if v not in (None, "")}


def _parked_step(automation, row, kind: str) -> tuple[int, dict] | None:
    """Where a parked run goes on from in the workflow as it is now: the step with the parked step's id (so a step
    added or removed before it doesn't move it), else the one at its position — if that is still a `kind` step."""
    actions = ((getattr(automation, "definition", None) or {}).get("actions") or [])[:MAX_ACTIONS_CAP]  # locate, not limit
    if row.step_id:
        for i, step in enumerate(actions):
            if isinstance(step, dict) and step.get("id") == row.step_id and step.get("kind") == kind:
                return i, step
        return None
    step = actions[row.step_index] if row.step_index < len(actions) else None
    return (row.step_index, step) if isinstance(step, dict) and step.get("kind") == kind else None


def resumed_context(session, row, index: int, output: dict) -> dict:
    """The context the steps after a parked step (an approval or a wait) run with: its snapshot (the event, a manual run's
    inputs, the earlier steps' outputs), the entry as it is now, the workspace's site and variables, and the parked step's
    `output`. The earlier steps' outputs come back under `_steps` (the caller files them). Also what an approval's preview of
    the next step is interpolated with, so it shows what the run will do."""
    group_id = row.group_id
    snap = row.snapshot or {}
    event = dict(snap.get("event") or {})
    context: dict = {
        "event": event,
        "previous": {},
        "depth": int(event.get("reaction_depth", 0) or 0),
        "site": _site_context(session, group_id),
        "vars": _variables_context(session, group_id),
    }
    if "input" in snap:  # a manual run's inputs
        context["input"] = snap["input"]
    entry_ctx = _entry_context(session, group_id, row.entry_id) if row.entry_id else None
    if entry_ctx is None:
        entry_ctx = snap.get("entry")
    if entry_ctx:
        context["entry"] = entry_ctx
    context.update(_item_contexts(session, group_id, event))
    steps = dict(snap.get("steps") or {})
    steps[str(index)] = {"output": output}
    if row.step_id:
        steps[str(row.step_id)] = {"output": output}
    context["_steps"] = steps
    return context


def _resume_turn(
    session,
    row,
    automation,
    step: dict,
    output: dict,
    *,
    approved: bool,
    user_id,
    logger,
    run_action,
    recorder,
    step_index: int | None = None,
    fresh_chain: bool = False,
) -> str:
    """Go on from the step after a parked one (an approval or a wait), once it holds the entry's turn: the step's
    `output` joins the earlier steps', and the steps after it run in a new run. `step_index`: where the parked step
    is in the workflow now (it was `row.step_index` when it parked)."""
    index = row.step_index if step_index is None else step_index
    from marvin.db.models.groups.automation_executions import AutomationExecutionModel

    from .recorder import ExecutionRecorder

    recorder = recorder or ExecutionRecorder(session, row.group_id)
    group_id = row.group_id

    snap = row.snapshot or {}
    context = resumed_context(session, row, index, output)
    if fresh_chain:
        context["depth"] = 0
    event = context["event"]
    steps = context.pop("_steps")
    context["_approved"] = approved
    if output.get("approval_id"):  # who approved, for what the steps after it make (actions/media.run_lineage)
        context["_approval"] = _approval_facts(row, output)
    elif (snap.get("approval") or None) and approved:
        context["_approval"] = snap["approval"]
    step_log: list[dict] = []
    context["_step_log"] = step_log
    with correlation_scope(event.get("correlation_id")), acting_for(event.get("app_account_id")), _running_scope(automation):
        exec_id = recorder.start(
            automation,
            automation.trigger_type or "event",
            targets_matched=1,
            capped=False,
            user_id=user_id,
            correlation_id=current_correlation_id.get(),
            retry_of_id=row.execution_id,
        )
        recorder.action(
            exec_id,
            target_index=row.target_index,
            target_ref=snap.get("target_ref"),
            action_index=index,
            action=step,
            status="success",
            output=output,
            duration_ms=0,
        )
        ok, steps_ok, steps_failed = _run_pipeline(
            session,
            group_id,
            automation,
            context,
            user_id=user_id,
            authorizer_role=resolve_authorizer_role(session, group_id, getattr(automation, "created_by", None)),
            logger=logger,
            run_action=run_action,
            recorder=recorder,
            exec_id=exec_id,
            target_index=row.target_index,
            target_ref=snap.get("target_ref"),
            step_log=step_log,
            gated=bool(snap.get("gated", True)),
            trigger_kind=snap.get("trigger_kind"),
            start_at=index + 1,
            resume_from={"steps": steps, "previous": output},
        )
        status = _run_status(ok, steps_ok + 1, int(context.pop("_parked", 0) or 0))
        recorder.finish(
            exec_id,
            status=status,
            error=context.get("_error"),
            targets_run=1,
            steps_ok=steps_ok + 1,
            steps_failed=steps_failed,
            handled=not ok and run_handled(step_log),
        )
        row.resumed_execution_id = exec_id if exec_id is not None and not isinstance(exec_id, str) else None
        parked = session.get(AutomationExecutionModel, row.execution_id) if row.execution_id else None
        if parked is not None and parked.status == "waiting":
            parked.status = "resumed"  # the run that waited is over; the one above carries on
        session.commit()
        _announce(session, group_id, automation, ok, context["depth"], user_id, context, run_id=exec_id or uuid4())
    return status
