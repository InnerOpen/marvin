"""Run a workflow's steps in order: skips, error handling, parking on a wait or approval, and On failure."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from .actions import AutomationActionError, IntegrationStepError
from .actions.approval import PARK
from .chain_guard import _run_key
from .matcher import explain, matches
from .recorder import NullRecorder
from .run_limits import workflow_max_steps
from .summary import step_summary


def _step_integration_slug(action: dict, context: dict) -> str | None:
    """The slug an integration step acted on: its own `integration`, or what a templated one (`${event.integration}`) came out as."""
    slug = action.get("integration")
    if isinstance(slug, str) and "${" in slug:
        from .matcher import interpolate

        return str(interpolate(slug, context) or "") or None
    return slug


def _ms_since(started: datetime) -> int:
    return int((datetime.now(UTC) - started).total_seconds() * 1000)


def _run_status(ok: bool, steps_ok: int, parked: int = 0) -> str:
    """success | partial | failed — or waiting, when every step that ran succeeded and a target waits at an approval."""
    if not ok:
        return "partial" if steps_ok else "failed"
    return "waiting" if parked else "success"


@dataclass
class _StepRunner:
    """Runs and records one step at a time for a pipeline, threading its outputs into the context."""

    session: Any
    group_id: Any
    automation: Any
    context: dict
    user_id: Any
    authorizer_role: Any
    logger: Any
    run_action: Callable
    recorder: Any
    exec_id: Any
    target_index: int
    target_ref: Any
    dry_run: bool
    step_log: list | None
    gated: bool = True
    trigger_kind: str | None = None
    error_mode: str = "policy"
    parked: bool = False
    """The run is waiting at an approval step: the rest of the pipeline doesn't run now (services/automation/approvals.py)."""
    """How a failed integration step is handled: "policy" (the provider's error policy) or "connection"
    (only its connection-level notify — the workflow has on_failure steps or opted out)."""

    def run(self, action: dict, action_index: int, *, on_failure: bool = False) -> AutomationActionError | None:
        """Run one step; returns its error (already recorded and logged), or None when it succeeded —
        including a failure the integration's error policy says to treat as success."""
        started = datetime.now(UTC)
        record = {"target_index": self.target_index, "target_ref": self.target_ref, "action_index": action_index, "action": action}
        if on_failure:
            record["on_failure"] = True
        when = action.get("when")
        if when and not matches(when, self.context):
            return self._skipped(action, record, when, started, on_failure)
        resume = self._resume(action_index, on_failure)
        if resume:
            self.context["_resume"] = resume
        # Which step of which run this is — a create step keys its entry on it, so the same event handled twice
        # doesn't create two (services/automation/actions/entry.py).
        # The rest names the run on what it makes (a media step's derivative records which workflow and step made it).
        self.context["_step"] = {
            "workflow": _run_key(self.automation),
            "index": action_index,
            "target": self.target_index,
            "on_failure": on_failure,
            "automation_id": getattr(self.automation, "id", None),
            "workflow_slug": getattr(self.automation, "slug", None),
            "workflow_name": getattr(self.automation, "name", None),
            "author_id": getattr(self.automation, "created_by", None),
            "step_id": action.get("id"),
        }
        try:
            out = self.run_action(
                self.session, self.group_id, action, self.context, user_id=self.user_id, authorizer_role=self.authorizer_role, dry_run=self.dry_run
            )
        except AutomationActionError as e:
            handling = self._handle(e, action_index, on_failure)
            if handling is not None and handling.succeed:
                # The provider says this failure doesn't matter (e.g. closing a listing that is already gone).
                return self._succeeded(
                    action, action_index, record, {"ignored": True, "code": e.code, "error": str(e)}, started, on_failure, handling
                )
            self.recorder.action(
                self.exec_id, **record, status="failed", error=str(e), duration_ms=_ms_since(started), handling=handling.record if handling else None
            )
            if self.step_log is not None:
                self.step_log.append(step_summary(self.session, action, error=str(e), on_failure=on_failure, handling=handling))
            if self.logger:
                what = "on_failure step" if on_failure else "action"
                self.logger.warning("automation '%s' %s kind=%s failed: %s", self.automation.slug, what, action.get("kind"), e)
            return e
        finally:
            self.context.pop("_resume", None)
            self.context.pop("_step", None)
        if not self.dry_run and isinstance(out, dict) and PARK in out:
            return self._park(action, action_index, record, out[PARK], started)
        if action.get("kind") == "integration" and not self.dry_run and not on_failure:
            from marvin.services.integrations import errors

            errors.step_succeeded(
                self.session,
                self.group_id,
                automation=self.automation,
                context=self.context,
                step_index=action_index,
                integration_slug=_step_integration_slug(action, self.context),
            )
        return self._succeeded(action, action_index, record, out, started, on_failure)

    def _succeeded(self, action: dict, action_index: int, record: dict, out, started: datetime, on_failure: bool, handling=None) -> None:
        self.recorder.action(
            self.exec_id, **record, status="success", output=out, duration_ms=_ms_since(started), handling=handling.record if handling else None
        )
        if self.step_log is not None:
            self.step_log.append(step_summary(self.session, action, output=out, on_failure=on_failure, handling=handling))
        out_dict = out if isinstance(out, dict) else {}
        self.context["previous"] = out_dict
        step_entry = {"output": out_dict}
        self.context["steps"][str(action_index)] = step_entry
        if action.get("id"):
            self.context["steps"][str(action["id"])] = step_entry  # $steps.<id>.output.*
        return None

    def _park(self, action: dict, action_index: int, record: dict, spec: dict, started: datetime) -> AutomationActionError | None:
        """Park the run at an approval or a wait step: keep what it needs to go on (and tell the approvers), record the
        step as waiting. The pipeline stops after it (``parked``); a decision (resume_after_approval) or the time
        coming (resume_after_wait) resumes it."""
        from . import approvals, waits

        is_wait = spec.get("kind") == "wait"
        try:
            row = (waits if is_wait else approvals).park(
                self.session,
                self.group_id,
                self.automation,
                self.context,
                exec_id=self.exec_id,
                step_index=action_index,
                target_index=self.target_index,
                step_id=action.get("id"),
                spec=spec,
                run={"target_ref": self.target_ref, "gated": self.gated, "trigger_kind": self.trigger_kind},
            )
        except AutomationActionError as e:
            self.recorder.action(self.exec_id, **record, status="failed", error=str(e), duration_ms=_ms_since(started))
            if self.step_log is not None:
                self.step_log.append(step_summary(self.session, action, error=str(e)))
            return e
        if is_wait:
            out = {"wait_id": str(row.id), "waiting_until": spec["resume_at"].isoformat()}
        else:
            out = {"approval_id": str(row.id), "message": row.message, "approvers": spec.get("approvers"), "expires_at": row.expires_at.isoformat()}
        self.recorder.action(self.exec_id, **record, status="waiting", output=out, duration_ms=_ms_since(started))
        if self.step_log is not None:
            self.step_log.append({**step_summary(self.session, action, output=out), "outcome": "waiting"})
        self.parked = True
        self.context["_parked"] = int(self.context.get("_parked") or 0) + 1
        return None

    def _skipped(self, action: dict, record: dict, when, started: datetime, on_failure: bool) -> None:
        """A step whose `when` is false: recorded as skipped (not failed), and nothing joins `steps` or `previous`, so a
        later step reading its output gets None. The verdicts say why (the dry run's "which branch")."""
        out = {"skipped": True, "when": explain(when, self.context)}
        self.recorder.action(self.exec_id, **record, status="skipped", output=out, duration_ms=_ms_since(started))
        if self.step_log is not None:
            self.step_log.append(step_summary(self.session, action, output=out, on_failure=on_failure, skipped=True))
        return None

    def _resume(self, action_index: int, on_failure: bool) -> dict | None:
        """On a retry run, the failed step gets its chain's partial progress and idempotency seed."""
        retry = self.context.get("_retry")
        if not retry or on_failure or action_index != retry.get("step_index"):
            return None
        return {
            "integration_id": retry.get("integration_id"),
            "action": retry.get("action"),
            "partial": retry.get("partial"),
            "seed": retry.get("seed"),
        }

    def _handle(self, error: AutomationActionError, action_index: int, on_failure: bool):
        """Apply the integration's error policy to a failed integration step (None: nothing applies)."""
        if self.dry_run or not isinstance(error, IntegrationStepError):
            return None
        from marvin.services.integrations import errors

        return errors.handle_failure(
            self.session,
            self.group_id,
            error,
            automation=self.automation,
            context=self.context,
            step_index=action_index,
            mode=errors.MODE_CONNECTION if on_failure else self.error_mode,
            run={"target_ref": self.target_ref, "gated": self.gated, "trigger_kind": self.trigger_kind},
            execution_id=self.exec_id,
            user_id=self.user_id,
        )


def _error_mode(defn: dict) -> str:
    """A workflow's own on_failure steps run instead of the provider's policy (its connection-level
    notify still fires), and `integration_errors: "fail"` opts out of the policy outright."""
    return "connection" if defn.get("on_failure") or defn.get("integration_errors") == "fail" else "policy"


def _run_pipeline(
    session,
    group_id,
    automation,
    context: dict,
    *,
    user_id,
    authorizer_role,
    logger,
    run_action,
    recorder=None,
    exec_id=None,
    target_index: int = 0,
    target_ref=None,
    dry_run: bool = False,
    step_log: list | None = None,
    gated: bool = True,
    trigger_kind: str | None = None,
    start_at: int = 0,
    resume_from: dict | None = None,
) -> tuple[bool, int, int]:
    """Run one automation's action pipeline in order, recording each step. Returns
    ``(all_ok, steps_ok, steps_failed)`` — counting the workflow's own steps, not its on_failure ones.

    A fresh `previous` is set so pipelines don't leak into each other; a failing step stops the rest
    (later steps usually depend on it) and runs the definition's `on_failure` steps, once, with the
    failure as ``${error.*}``. Each step's summary is appended to ``step_log`` when given.

    A retry resumes the pipeline at ``start_at`` with the earlier steps' outputs from ``resume_from``
    (``{steps, previous}``) — the steps before it already ran and never run again.
    """
    recorder = recorder or NullRecorder()
    defn = automation.definition or {}
    step_limit = workflow_max_steps(session, group_id)
    actions = (defn.get("actions") or [])[:step_limit]
    if logger and len(defn.get("actions") or []) > step_limit:
        logger.warning("automation '%s' has %d steps; only the first %d run (workflow step limit)", automation.slug, len(defn["actions"]), step_limit)
    # Fresh per-run scratch so pipelines don't leak. `steps` is addressable by position ("0") and by
    # an action's optional `id`; `previous` is the last step's output (an alias for the common case).
    context["previous"] = dict((resume_from or {}).get("previous") or {})
    context["steps"] = dict((resume_from or {}).get("steps") or {})
    context.pop("_error", None)
    context.pop("error", None)
    step = _StepRunner(
        session=session,
        group_id=group_id,
        automation=automation,
        context=context,
        user_id=user_id,
        authorizer_role=authorizer_role,
        logger=logger,
        run_action=run_action,
        recorder=recorder,
        exec_id=exec_id,
        target_index=target_index,
        target_ref=target_ref,
        dry_run=dry_run,
        step_log=step_log,
        gated=gated,
        trigger_kind=trigger_kind,
        error_mode=_error_mode(defn),
    )
    for action_index, action in enumerate(actions):
        if action_index < start_at:
            continue
        error = step.run(action, action_index)
        if step.parked:  # waiting for a person: the steps after this one run when it is decided
            return True, action_index - start_at + 1, 0
        if error is not None:
            context["_error"] = str(error)
            _run_on_failure(step, defn.get("on_failure") or [], error, action, action_index, first_index=len(actions))
            return False, action_index - start_at, 1
    return True, len(actions) - start_at, 0


def _run_on_failure(step: _StepRunner, handlers: list, error: AutomationActionError, action: dict, action_index: int, *, first_index: int) -> None:
    """Run the definition's `on_failure` steps after a step failed — same run, same entry, with
    ``${error.message}``, ``${error.code}`` (the integration's stable reason, when it gave one),
    ``${error.step}`` (the failed step's id, else its position), ``${error.kind}`` and ``${error.at}``.

    They run once: a failing on_failure step stops the rest and has no handler of its own, so a
    broken handler can never loop. Recorded after the workflow's steps, labelled as on-failure."""
    if not handlers:
        return
    step.context["error"] = {
        "message": str(error),
        "code": error.code,
        "step": str(action.get("id") or action_index),
        "kind": action.get("kind"),
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    for offset, handler in enumerate(handlers[: workflow_max_steps(step.session, step.group_id)]):
        if step.run(handler, first_index + offset, on_failure=True) is not None:
            return
