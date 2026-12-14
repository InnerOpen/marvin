"""The inner steps a container step (`repeat`, `parallel`) runs: what they share with each other and with no one else.

They run through `run_action` directly, not through the engine's step runner: an integration step inside a container
gets no error policy of its own (no retry, review or alert from the provider's contract); its failure is the
container's.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from ..matcher import matches
from .approval import PARK
from .base import AutomationActionError, run_action

_MISSING = object()


@contextmanager
def scoped(context: dict, keys: tuple[str, ...]) -> Iterator[dict]:
    """Restore `keys` of the run's context afterwards, so nothing set inside leaks past the step. Yields what they were."""
    saved = {key: context.get(key, _MISSING) for key in keys}
    try:
        yield {key: None if value is _MISSING else value for key, value in saved.items()}
    finally:
        for key, value in saved.items():
            if value is _MISSING:
                context.pop(key, None)
            else:
                context[key] = value


def run_inner_steps(
    session, group_id, steps: list[dict], context: dict, outer: dict, *, key_prefix: str, inside: str, **run
) -> tuple[dict, dict, tuple | None]:
    """The steps in order: their outputs by id (or position), the last one's output, and the first failure as
    (step, error). A step's `_step.index` is ``<key_prefix>.<position>`` (idempotency keys are built from it);
    `inside` names the container for the error of a step that tries to wait."""
    outputs: dict[str, Any] = {}
    last: dict = {}
    for j, step in enumerate(steps):
        key = str(step.get("id") or j)
        when = step.get("when")
        if when and not matches(when, context):
            outputs[key] = {"skipped": True}
            continue
        context["_step"] = {**outer, "index": f"{key_prefix}.{j}", "step_id": step.get("id")}
        try:
            out = run_action(session, group_id, step, context, **run)
        except AutomationActionError as e:
            return outputs, last, (key, e)
        if PARK in out:  # an executor that parks (none allowed here; a guard, not a path)
            return outputs, last, (key, AutomationActionError(f"a step inside {inside} can't wait"))
        outputs[key] = last = out
        context["previous"] = out
        if step.get("id"):
            context["steps"][str(step["id"])] = {"output": out}
    return outputs, last, None
