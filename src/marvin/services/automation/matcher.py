"""Condition matching + value interpolation for Flavor B automations.

Pure functions over a plain `context` dict (no DB, no I/O) so they are cheap and fully unit-testable.
The context the engine passes looks like::

    {
      "event":    {"event_type": "entry_published", "entry_id": "...", "entry_type": "recipe", ...},
      "previous": {"summary": "...", ...},   # output of the last action, if any
    }

Conditions reference fields by dotted path (e.g. ``"event.entry_type"``); action inputs may embed
``"$event.entry_id"`` / ``"$previous.summary"`` templates, resolved by :func:`interpolate`.
"""

import re
from collections.abc import Iterator
from typing import Any

# Supported condition operators. `changed*` key on an update's diff (event.changed_fields/before/
# after); the field's last segment names the field (so `entry.status` → the "status" diff key; a type's own
# field is `data.<key>`).
_OPS = (
    "eq", "neq", "contains", "in", "starts_with", "exists", "changed", "changed_from", "changed_to",
    "gt", "gte", "lt", "lte", "longer_than", "shorter_than",
)  # fmt: skip
_GROUPS = ("all", "any", "not")
# Length comparisons: the text's characters (a list's items) against a number; nothing there is length 0.

# Number comparisons: both sides read as numbers (typed-in text too); anything else fails closed.
_COMPARE = {"gt": lambda a, b: a > b, "gte": lambda a, b: a >= b, "lt": lambda a, b: a < b, "lte": lambda a, b: a <= b}

# An expression holds no other "${": each attempt stops at the next one, so unfinished text is read in one pass.
_BRACED = re.compile(r"\$\{((?:[^}$]++|\$(?!\{))++)\}")
# A workspace Variable as the Variables page writes it, `{{SHOP_URL}}`: upper case, as its slug is. A lower-case `{{name}}` is
# a recipe's setup placeholder (filled before a workflow is saved) or an email template's own, and is left alone.
VARIABLE_REF = re.compile(r"\{\{\s*([A-Z][A-Z0-9_]*)\s*\}\}")
# Both forms in one pass, so a value filled in is never read again as a template.
_ANY_REF = re.compile(rf"{_BRACED.pattern}|{VARIABLE_REF.pattern}")

_TRUE_WORDS = frozenset({"true", "yes", "on", "1"})
_FALSE_WORDS = frozenset({"false", "no", "off", "0"})


def as_bool(text: str) -> bool | None:
    """`true`/`yes`/`on`/`1` → True, `false`/`no`/`off`/`0` → False (any case); else None."""
    word = text.strip().lower()
    return True if word in _TRUE_WORDS else False if word in _FALSE_WORDS else None


def as_number(text: str) -> int | float | None:
    """`45` → 45, `12.5` → 12.5; anything else → None."""
    try:
        return int(text)
    except ValueError:
        try:
            return float(text)
        except ValueError:
            return None


def _like(actual: Any, expected: Any) -> Any:
    """Read a condition's typed-in text as the kind of value it is compared with: the editor sends
    every value as text, so `<checkbox> != "true"` would otherwise never see the checkbox's True."""
    if not isinstance(expected, str) or isinstance(actual, str) or actual is None:
        return expected
    if isinstance(actual, bool):
        converted = as_bool(expected)
    elif isinstance(actual, int | float):
        converted = as_number(expected)
    else:
        converted = None
    return expected if converted is None else converted


def _number(value: Any) -> int | float | None:
    """A value as a number for gt/lt: a number as it is, numeric text converted; a yes/no or anything else is None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return value
    return as_number(value.strip()) if isinstance(value, str) else None


def resolve_path(path: str, context: dict) -> Any:
    """Resolve a dotted path (``"event.entry_type"``) against the context; None if any hop misses.

    A numeric hop indexes a list (``"event.payload.data.object.inventory_counts.0.quantity"``) — senders
    such as Square put the interesting record inside an array.
    """
    cur: Any = context
    for part in str(path).split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return None
    return cur


def _lookup(expr: str, context: dict) -> Any:
    """A template's value: its path resolved, then its filters (``|date:"%d %b"|default:"—"``, filters.py) applied in
    turn. An unknown filter gives None."""
    if "|" not in expr:
        return resolve_path(expr.strip(), context)
    from .filters import apply_chain, split_expression

    path, *chain = split_expression(expr)
    return apply_chain(resolve_path(path, context), chain)


def interpolate(value: Any, context: dict) -> Any:
    """Resolve ``$event.*`` / ``$previous.*`` / ``$steps.<id>.output.*`` templates in a value
    (recursing dicts/lists). Three forms:

    * a whole-string bare template (``"$event.entry_id"``) → the raw referenced value (type preserved);
    * a whole-string braced template (``"${event.count}"``) → also the raw value (type preserved);
    * **embedded** braces (``"Summary: ${previous.summary}"``) → each ``${path}`` replaced by its
      stringified value, result is a string (None → empty string).

    Non-template values pass through unchanged; unknown references resolve to None (or "" when embedded).
    ``${path|filter|filter:arg}`` turns the value first (filters.py: url, date, default, truncate…).
    ``{{SLUG}}`` in text is the workspace Variable of that name (the run's ``vars``); one the run has no Variable for stays
    as written, so a typo shows, and a header's or an integration argument's own ``{{SLUG}}`` (a Secret) is left to it.
    """
    if isinstance(value, str):
        if "${" in value and (whole := _BRACED.fullmatch(value.strip())):  # exactly "${path}" — keep the value's type
            return _lookup(whole.group(1), context)
        if "{{" in value and context.get("vars"):
            return _ANY_REF.sub(lambda m: _filled(m, context), value)
        if "${" in value:
            return _BRACED.sub(lambda m: _stringify(_lookup(m.group(1), context)), value)
        if value.startswith("$"):  # legacy bare whole-string "$path"
            return resolve_path(value[1:], context)
        return value
    if isinstance(value, dict):
        return {k: interpolate(v, context) for k, v in value.items()}
    if isinstance(value, list):
        return [interpolate(v, context) for v in value]
    return value


def _filled(match: re.Match, context: dict) -> str:
    if match.group(1) is not None:
        return _stringify(_lookup(match.group(1), context))
    return str(context["vars"].get(match.group(2), match.group(0)))


def _stringify(v: Any) -> str:
    return "" if v is None else str(v)


def diff_key(field: Any) -> str:
    """The diff key a `changed*` condition's field names: the last segment (`entry.status` → "status"), or from
    `data` on for an entry-type field (`entry.data.price` → "data.price", as changed_fields lists it)."""
    parts = str(field or "").split(".")
    return ".".join(parts[parts.index("data") :]) if "data" in parts[:-1] else parts[-1]


def _operands(cond: dict, context: dict) -> tuple[Any, Any]:
    """The (actual, expected) pair a leaf condition compares — shared by matching and the dry run's
    explanation, so what the checklist shows is what was compared.

    Change-aware operators key on an update's diff, not the live value: the field's last segment
    names the diff key (so "entry.status" and "status" both mean the "status" field). For `changed`
    the pair is (the changed field names, that key).
    """
    field = cond.get("field")
    op = cond.get("op", "eq")
    if op in ("changed", "changed_from", "changed_to"):
        key = diff_key(field)
        if op == "changed":
            return resolve_path("event.changed_fields", context) or [], key
        side = "after" if op == "changed_to" else "before"
        return resolve_path(f"event.{side}.{key}", context), interpolate(cond.get("value"), context)
    actual = resolve_path(field, context) if field else None
    return actual, interpolate(cond.get("value"), context)


def _match_one(cond: dict, context: dict) -> bool:
    op = cond.get("op", "eq")
    actual, expected = _operands(cond, context)

    if op == "changed":
        return expected in actual
    if op in ("changed_from", "changed_to"):
        return actual == expected

    if op == "exists":
        # `value: false` inverts to "must not exist" — also typed as text ("false"), as the editor's condition rows save it.
        want = (
            expected if isinstance(expected, bool) else (as_bool(expected) if isinstance(expected, str) and as_bool(expected) is not None else True)
        )
        return (actual is not None) == want
    if op in ("longer_than", "shorter_than"):
        limit = _number(expected)
        if limit is None:
            return False
        length = len(actual) if isinstance(actual, list | dict) else len(str(actual)) if actual is not None else 0
        return length > limit if op == "longer_than" else length < limit
    if op == "eq":
        return actual == _like(actual, expected)
    if op == "neq":
        return actual != _like(actual, expected)
    if op == "contains":
        if actual is None:
            return False
        try:
            return expected in actual  # substring or membership
        except TypeError:
            return False
    if op == "in":
        # actual is one of a list; a comma-separated string is accepted for the guided UI.
        options = [v.strip() for v in expected.split(",")] if isinstance(expected, str) else expected
        try:
            return actual in options
        except TypeError:
            return False
    if op == "starts_with":
        return isinstance(actual, str) and actual.startswith(str(expected))
    if op in _COMPARE:
        a, b = _number(actual), _number(expected)
        return a is not None and b is not None and _COMPARE[op](a, b)
    # Unknown operator → fail closed (never silently "match everything").
    return False


def _eval(cond: dict, context: dict) -> bool:
    """Evaluate a condition node — a leaf ``{field, op, value}`` or a boolean group:
    ``{all: [...]}`` (AND), ``{any: [...]}`` (OR), ``{not: <cond>}``. Groups nest arbitrarily."""
    if not isinstance(cond, dict):
        return False
    if "all" in cond:
        return all(_eval(c, context) for c in (cond["all"] or []))
    if "any" in cond:
        return any(_eval(c, context) for c in (cond["any"] or []))
    if "not" in cond:
        return not _eval(cond["not"], context)
    return _match_one(cond, context)


def matches(conditions, context: dict) -> bool:
    """True if the conditions hold. A top-level LIST is an implicit AND (the common case); a single
    group dict (``{any: […]}`` etc.) is evaluated directly. No conditions → always matches."""
    if not conditions:
        return True
    if isinstance(conditions, list):
        return all(_eval(c, context) for c in conditions if isinstance(c, dict))
    return _eval(conditions, context)


def condition_leaves(node: Any, path: str = "") -> Iterator[tuple[str, dict]]:
    """Every leaf under a condition node or list of them, with its path below `path`: what a check of a definition walks.
    A node with a group key is that group, as `_eval` reads it (a `field` beside it is never compared); where a node has
    several group keys every one is walked, though `_eval` takes only the first."""
    if isinstance(node, list):
        for i, child in enumerate(node):
            yield from condition_leaves(child, f"{path}[{i}]")
    elif isinstance(node, dict):
        groups = [g for g in _GROUPS if g in node]
        if not groups:
            yield path, node
        for group in groups:
            yield from condition_leaves(node[group], f"{path}.{group}")


def explain(conditions, context: dict) -> list[dict]:
    """Each condition's verdict with the values it compared — the dry run's checklist.

    A leaf reads ``{field, op, value, actual, expected, pass}`` (``value`` as written, ``expected``
    after interpolation); a group reads ``{group: all|any|not, children, pass}``. Mirrors
    :func:`matches` — a top-level list is an implicit AND and skips non-dict items — so every
    top-level node passing is exactly ``matches(conditions, context)``.
    """
    if not conditions:
        return []
    nodes = conditions if isinstance(conditions, list) else [conditions]
    return [_explain(c, context) for c in nodes if isinstance(c, dict)]


def _explain(cond, context: dict) -> dict:
    if not isinstance(cond, dict):
        return {"invalid": True, "pass": False}  # `_eval` fails a non-dict node closed too
    for group in ("all", "any"):
        if group in cond:
            children = [_explain(c, context) for c in (cond[group] or [])]
            verdicts = (c["pass"] for c in children)
            return {"group": group, "children": children, "pass": all(verdicts) if group == "all" else any(verdicts)}
    if "not" in cond:
        child = _explain(cond["not"], context)
        return {"group": "not", "children": [child], "pass": not child["pass"]}
    actual, expected = _operands(cond, context)
    return {
        "field": cond.get("field"),
        "op": cond.get("op", "eq"),
        "value": cond.get("value"),
        "actual": actual,
        "expected": expected,
        "pass": _match_one(cond, context),
    }
