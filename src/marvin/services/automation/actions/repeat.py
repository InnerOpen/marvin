"""Executor for the ``repeat`` step: its inner steps once for each item of a list.

``{"kind": "repeat", "for_each": "${steps.people.output.rows}", "as": "person", "steps": [...]}`` — each item is
``${person.*}`` (``as``, default ``item``) with ``${each.index}`` / ``${each.number}`` / ``${each.count}``; an inner
step reads the ones before it for the same item as ``${steps.<id>.output}``, and nothing of one item leaks into the
next. Inner steps run through the same executors as top-level ones, keyed per item (``_step.index`` =
``<step>.<item id, or its place>.<inner>``) so a create step makes one entry per item and the same event handled
twice makes none again, whatever order the list comes in. A run can't park mid-loop, so a wait, an approval or another repeat isn't allowed inside.
"""

from __future__ import annotations

from typing import Any

from marvin.schemas.group.automation_definition import MAX_REPEAT_ITEMS as MAX_ITEMS
from marvin.schemas.group.automation_definition import NOT_IN_A_CONTAINER
from marvin.schemas.group.automation_definition import RESERVED_ITEM_NAMES as RESERVED

from ..matcher import interpolate
from .base import AutomationActionError, register_action
from .inner import run_inner_steps, scoped


def _items(value: Any) -> list:
    """The list to repeat over: a list as it is, one object as itself, comma-separated text split; nothing → none."""
    if value is None or value == "":
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    return [value]


def _check(action: dict) -> tuple[str, list[dict]]:
    name = str(action.get("as") or "item")
    if name in RESERVED:
        raise AutomationActionError(f"a repeat's item can't be called “{name}”: a run already reads that name")
    steps = [s for s in action.get("steps") or [] if isinstance(s, dict)]
    if not steps:
        raise AutomationActionError("a repeat needs steps to repeat")
    if any(s.get("kind") == "agent" for s in steps):
        raise AutomationActionError("a repeat can't hold an agent step: it would run the agent once per item, unbounded")
    if inside := sorted({str(s.get("kind")) for s in steps} & set(NOT_IN_A_CONTAINER)):
        raise AutomationActionError(f"a repeat can't hold a {', '.join(inside)} step: a run can't wait in the middle of a loop")
    return name, steps


@register_action("repeat")
def run_repeat_action(session, group_id, action: dict, context: dict, *, user_id=None, authorizer_role=None, dry_run=False) -> dict:
    name, steps = _check(action)
    every = _items(interpolate(action.get("for_each"), context))
    limit = max(1, min(int(action.get("limit") or MAX_ITEMS), MAX_ITEMS))
    items, stop = every[:limit], (action.get("on_item_error") or "stop") == "stop"
    results: list[dict] = []
    errors: list[dict] = []
    with scoped(context, (name, "each", "steps", "previous", "_step")) as saved:
        outer = dict(saved["_step"]) if isinstance(saved["_step"], dict) else {}
        for i, item in enumerate(items):
            context[name] = item
            context["each"] = {"index": i, "number": i + 1, "count": len(items)}
            context["steps"] = dict(saved["steps"]) if isinstance(saved["steps"], dict) else {}
            outputs, _, failure = run_inner_steps(
                session, group_id, steps, context, outer, key_prefix=f"{outer.get('index')}.{_item_key(item, i)}", inside="a repeat",
                user_id=user_id, authorizer_role=authorizer_role, dry_run=dry_run,
            )  # fmt: skip
            results.append(outputs)
            if failure is None:
                continue
            step, error = failure
            errors.append({"index": i, "step": step, "error": str(error)})
            if stop:
                done = f" ({i} done before it)" if i else ""
                raise AutomationActionError(f"item {i + 1} of {len(items)}, step {step}: {error}{done}", code=getattr(error, "code", None))
    if items and len(errors) == len(items):
        raise AutomationActionError(f"every item failed — the first: step {errors[0]['step']}: {errors[0]['error']}")
    out = {"count": len(items), "done": len(items) - len(errors), "failed": len(errors), "results": results, "errors": errors}
    if len(every) > len(items):
        out["left_out"] = len(every) - len(items)  # past the limit
    return out


def _item_key(item, i: int) -> str:
    """What tells this item apart in a step's key: its id when it has one (a gathered row), so the same item is the same
    whatever order the list comes in; else its place."""
    ident = item.get("id") if isinstance(item, dict) else None
    return str(ident) if ident else str(i)
