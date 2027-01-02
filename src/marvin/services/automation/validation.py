"""Per-trigger condition-field catalog + coherence validation for Flavor B automations.

The matcher context differs by trigger: an entry-lifecycle event exposes ``entry.*``, an incoming
webhook exposes ``event.payload.*``, a chained trigger exposes ``event.automation_slug``, and so on.
Conditions are authored as free-text dotted paths, so it is easy to reference a namespace the
trigger never provides — e.g. ``entry.entry_type`` under an ``incoming_webhook`` trigger — which
then *silently never matches* (the path resolves to None). This module:

  * advertises the fields available per trigger (``condition_field_catalog``) so the builder can
    offer a guided picker instead of a blank text box, and
  * validates a definition (``validate_definition``) and returns human-readable issues, so the same
    mismatch surfaces as a warning at author time rather than a workflow that quietly does nothing.

Validation is advisory (warnings), not a hard gate: payload shapes are caller-defined and advanced
authors may map fields the catalog can't know about. The engine remains the source of truth for
execution; this only helps authors avoid the silent-no-op footgun.
"""

from typing import Any

from .matcher import _OPS, condition_leaves

# Fields conditions can reference, grouped by the namespace each trigger's context exposes.
# NOTE: conditions are evaluated BEFORE any action runs, so `previous.*` / `steps.*` are never
# available here — only trigger-provided context is.

_EVENT_TYPE_FIELD = {
    "field": "event.event_type",
    "label": "Event type",
    "description": "The machine name of the triggering event.",
}

# Entry-lifecycle triggers load the referenced entry into the context as `entry.*`.
_ENTRY_FIELDS = [
    {"field": "entry.entry_type", "label": "Entry type", "description": "The entry's type slug, e.g. 'recipe'."},
    {"field": "entry.status", "label": "Status", "description": "draft | published | archived | inbox | trashed…"},
    {"field": "entry.title", "label": "Title", "description": "The entry title (use with 'contains')."},
    {"field": "entry.slug", "label": "Slug", "description": "The entry's URL slug."},
    {"field": "entry.id", "label": "Entry ID", "description": "The entry's UUID."},
    # Change detection (populated on entry_updated). before/after carry only the changed fields, so
    # `event.after.status == review` means "status changed to review".
    {
        "field": "event.after.status",
        "label": "Status changed to…",
        "description": "New status, only if it changed (e.g. 'review'). Empty if status didn't change.",
    },
    {"field": "event.before.status", "label": "Status changed from…", "description": "Prior status, only if it changed (e.g. 'draft')."},
    {
        "field": "event.changed_fields",
        "label": "Changed fields",
        "description": "Which fields changed — use with 'contains' (e.g. contains 'status', or 'data.price' for the type's own field).",
    },
    {
        "field": "event.after.data.",
        "label": "Type field changed to…",
        "description": "New value of an entry-type field that changed (event.after.data.price); long text and secrets read ‹elided›.",
    },
    {
        "field": "event.before.data.",
        "label": "Type field changed from…",
        "description": "Prior value of a type field that changed (event.before.data.price).",
    },
    {
        "field": "entry.data.",
        "label": "Type field",
        "description": "A field of the entry's type, e.g. entry.data.price (op 'changed': did it change?).",
    },
]

_WEBHOOK_FIELDS = [
    {"field": "event.webhook_slug", "label": "Webhook", "description": "Which incoming webhook fired."},
    {
        "field": "event.payload.",
        "label": "Payload field…",
        "description": "A field from the POST body, e.g. event.payload.type. Shape is caller-defined.",
    },
]

_CHAINED_FIELDS = [
    {"field": "event.automation_slug", "label": "Source workflow", "description": "The workflow that just ran / failed."},
]

# What each trigger type puts in the match context, keyed by trigger.type.
# The `namespaces` set is used for validation; `fields` is the builder's suggestion list.
_TRIGGER_CONTEXT: dict[str, dict] = {
    "event": {"namespaces": {"event", "entry"}, "fields": [_EVENT_TYPE_FIELD, *_ENTRY_FIELDS]},
    "incoming_webhook": {"namespaces": {"event"}, "fields": [_EVENT_TYPE_FIELD, *_WEBHOOK_FIELDS]},
    "chained": {"namespaces": {"event"}, "fields": [_EVENT_TYPE_FIELD, *_CHAINED_FIELDS]},
    "on_error": {"namespaces": {"event"}, "fields": [_EVENT_TYPE_FIELD, *_CHAINED_FIELDS]},
    "manual": {"namespaces": {"event"}, "fields": [_EVENT_TYPE_FIELD]},
    "schedule": {"namespaces": {"event"}, "fields": [_EVENT_TYPE_FIELD]},
    "mcp": {"namespaces": {"event"}, "fields": [_EVENT_TYPE_FIELD]},
}

# Triggers whose context includes a specific entry (so entry.* resolves + entry-shaped actions work).
_ENTRY_TRIGGERS = {"event"}

ITEM_KINDS = ("asset", "resource")


def subject_of(definition: dict | None) -> str:
    """What a run's steps act on by default: an asset/resource target's rows, an asset/resource event's item
    (its name says which; the engine binds `$event.asset_id` / `$event.resource_id`), else an entry."""
    definition = definition or {}
    target = definition.get("target") or {}
    if isinstance(target, dict) and target.get("entity") in ITEM_KINDS:
        return target["entity"]
    trig = definition.get("trigger") or {}
    event = str(trig.get("event") or "") if trig.get("type", "event") == "event" else ""
    return next((kind for kind in ITEM_KINDS if kind in event), "entry")


def run_inputs(definition: dict | None) -> list[dict]:
    """A manual trigger's run inputs (services/automation/inputs.py); [] for any other trigger."""
    trig = (definition or {}).get("trigger") or {}
    return [i for i in trig.get("inputs") or [] if isinstance(i, dict)] if trig.get("type") == "manual" else []


def has_entry_input(definition: dict | None) -> bool:
    """A manual workflow whose run asks for an entry: it acts on that entry, as an entry event's run would."""
    return any(i.get("type") == "entry" for i in run_inputs(definition))


def has_entry_subject(definition: dict | None) -> bool:
    """Whether every run has an entry to act on: an entry target's rows, or an event about an entry (`entry_*`, and
    the asset/resource/tag links to one — the builder's "Entries" group). What `attach_as` and `source: role:<role>`
    on a media step need."""
    from marvin.services.events.event_catalog import canonical_event_type, get_catalog_entry

    definition = definition or {}
    target = definition.get("target")
    if isinstance(target, dict):
        return (target.get("entity") or "entry") == "entry"
    if has_entry_input(definition):
        return True
    trig = definition.get("trigger") or {}
    if trig.get("type", "event") != "event" or not isinstance(trig.get("event"), str):
        return False
    event = canonical_event_type(trig["event"])
    entry = get_catalog_entry(event)
    return event.startswith("entry_") or (entry is not None and entry.trigger_group == "Entries")


def entry_link_issues(definition: dict | None) -> list[dict]:
    """A step that needs the run's entry where runs have none: a media step's `attach_as` (without `attach_to`) or `source: role:<role>`, an
    integration step's `attach_as`. ERROR-level with their path (an agent's draft stops on them; the editor warns)."""
    if has_entry_subject(definition):
        return []
    issues: list[dict] = []
    for _list_key, where, _i, path, step in iter_steps(definition):
        if step.get("kind") not in ("media", "integration"):
            continue
        if step.get("attach_as") and not (step.get("kind") == "media" and step.get("attach_to")):
            issues.append(
                {
                    "level": "error",
                    "where": where,
                    "path": f"{path}.attach_as",
                    "message": "attach_as links the new image to the run's entry, but this workflow's runs have none: trigger it on "
                    "an entry event (or asset_attached_to_entry), target entries, or name the entry with attach_to.",
                }
            )
        if step.get("kind") == "media" and str(step.get("source") or "").startswith("role:"):
            issues.append(
                {
                    "level": "error",
                    "where": where,
                    "path": f"{path}.source",
                    "message": f"“{step['source']}” takes the entry's image in that role, but this workflow's runs have no entry: "
                    "name the asset (an id, a slug, ${asset.id}) or run it on entries.",
                }
            )
    return issues


def record_person_issues(definition: dict | None) -> list[dict]:
    """A record step acts for the site person whose action started the run (actions/record.py), which only a run started by a site
    person's record or file event has; and it acts on the event's record by default only when the event is about a saved record.
    ERROR-level with their path (an agent's draft stops on them; the editor warns)."""
    from .actions.record import MEMBER_PERSON_EVENTS

    trig = (definition or {}).get("trigger") or {}
    event = trig.get("event") if trig.get("type", "event") == "event" and isinstance(trig.get("event"), str) else None
    issues: list[dict] = []
    for _list_key, where, _i, path, step in iter_steps(definition):
        if step.get("kind") != "record":
            continue
        if event not in MEMBER_PERSON_EVENTS:
            message = (
                "A record step acts only for the site person whose action started the run, and this trigger has none: trigger the "
                f"workflow on {', '.join(MEMBER_PERSON_EVENTS)} (a manual, scheduled, webhook or entry run would be refused)."
            )
            issues.append({"level": "error", "where": where, "path": f"{path}.kind", "message": message})
        elif event != "app_record_saved" and not step.get("record"):
            message = f"On {event} the run has no saved record to act on: name one with `record` (an id or a template)."
            issues.append({"level": "error", "where": where, "path": f"{path}.record", "message": message})
    return issues


def condition_field_catalog() -> dict[str, list[dict]]:
    """Suggested condition fields per trigger type — advertised by /api/automations/options."""
    return {ttype: cfg["fields"] for ttype, cfg in _TRIGGER_CONTEXT.items()}


def _namespaces_for(trigger_type: str) -> set[str]:
    return _TRIGGER_CONTEXT.get(trigger_type, _TRIGGER_CONTEXT["event"])["namespaces"]


def _issue(level: str, message: str, where: str, index: int | None = None) -> dict:
    out: dict[str, Any] = {"level": level, "message": message, "where": where}
    if index is not None:
        out["index"] = index
    return out


def validate_definition(definition: dict | None, max_steps: int | None = None) -> list[dict]:
    """Return advisory issues for a definition (never raises). Empty list = looks coherent.

    Each issue is ``{level: "warning"|"error", message, where, index?}``. The most valuable check is
    a condition (or entry-shaped action) that references an ``entry`` the trigger never provides.
    """
    issues: list[dict] = []
    definition = definition or {}
    trig = definition.get("trigger") or {}
    ttype = trig.get("type", "event")
    namespaces = _namespaces_for(ttype)
    # A `target` selector that yields entries hydrates `entry.*` for every matched row — so entry
    # conditions/actions are valid even under a trigger (webhook/manual) that has no inherent entry.
    target = definition.get("target") or {}
    has_target_entry = bool(target) and target.get("entity", "entry") == "entry"
    has_entry = (ttype in _ENTRY_TRIGGERS) or has_target_entry or has_entry_input(definition)
    if has_target_entry or has_entry_input(definition):
        namespaces = namespaces | {"entry"}
    if run_inputs(definition):
        namespaces = namespaces | {"input"}
    # An asset/resource target (or event) hydrates `asset.*` / `resource.*` the same way.
    subject = subject_of(definition)
    if subject in ITEM_KINDS:
        namespaces = namespaces | {subject}

    # ── Conditions ────────────────────────────────────────────────────────────
    for i, top in enumerate(definition.get("conditions") or []):
        for _, cond in condition_leaves(top):
            field = str(cond.get("field") or "")
            seg = field.split(".")[0] if field else ""
            op = cond.get("op", "eq")

            if not field:
                issues.append(_issue("warning", "Condition has no field — it won't do anything.", "condition", i))
            elif seg in ("previous", "steps"):
                issues.append(
                    _issue(
                        "warning",
                        f"Condition uses “{field}”, but step outputs aren't available in conditions (conditions are evaluated before any step runs).",
                        "condition",
                        i,
                    )
                )
            elif seg == "entry" and not has_entry:
                issues.append(
                    _issue(
                        "warning",
                        f"Condition uses “{field}”, but this {_pretty(ttype)} trigger has no entry — "
                        "this condition will never match. Use event.payload.* (webhook) or an entry trigger.",
                        "condition",
                        i,
                    )
                )
            elif seg and seg not in namespaces and seg not in ("event", "entry", "site", "vars", *ITEM_KINDS):
                issues.append(
                    _issue(
                        "warning",
                        f"Condition field “{field}” isn't in this trigger's context (available: {', '.join(sorted(namespaces))}).",
                        "condition",
                        i,
                    )
                )

            if op not in _OPS:
                issues.append(_issue("warning", f"Unknown condition operator “{op}”.", "condition", i))

    # ── Actions ───────────────────────────────────────────────────────────────
    from .engine import MAX_ACTIONS

    step_limit = max_steps or MAX_ACTIONS  # the workspace's step limit when the caller knows it
    actions = definition.get("actions") or []
    if not actions:
        issues.append(_issue("warning", "This workflow has no steps, so it does nothing.", "action"))
    elif len(actions) > step_limit:
        issues.append(
            _issue(
                "warning",
                f"This workflow has {len(actions)} steps, but only the first {step_limit} will run "
                f"(the rest are ignored). Split it into chained workflows.",
                "action",
            )
        )

    for i, act in enumerate(actions):
        issues.extend(_step_issues(act, i, "action", ttype, has_entry, subject))
        if isinstance(act, dict) and act.get("kind") == "parallel":
            held = len(inner_steps(act))
            if held > step_limit:
                issues.append(
                    _issue(
                        "warning",
                        f"This parallel step's branches hold {held} steps, over this workspace's limit of {step_limit} "
                        "steps per workflow — it will fail when it runs. Trim a branch or raise the limit.",
                        "action",
                        i,
                    )
                )
    # Steps that run when one above fails — same entry, same checks.
    on_failure = definition.get("on_failure") or []
    if len(on_failure) > step_limit:
        issues.append(_issue("warning", f"On failure has {len(on_failure)} steps, but only the first {step_limit} will run.", "on_failure"))
    for i, act in enumerate(on_failure):
        issues.extend(_step_issues(act, i, "on_failure", ttype, has_entry, subject))

    # What would certainly go wrong at run time (a query shape nothing reads, an entry op on an asset target) —
    # advisory here, where hand-written JSON is kept lenient; an agent's draft gets the same as errors.
    issues.extend(
        {**issue, "level": "warning"}
        for issue in query_issues(definition) + item_target_issues(definition) + entry_link_issues(definition) + record_person_issues(definition)
    )
    issues.extend(unattended_trash_issues(definition))
    issues.extend(unasked_delete_issues(definition))
    issues.extend(unasked_template_issues(definition))
    issues.extend(when_issues(definition))
    issues.extend(variable_issues(definition))
    return issues


def unasked_delete_issues(definition: dict | None) -> list[dict]:
    """A delete_entries step that deletes for good with no approval for admins before it: deleting for good stays a
    person's decision (an admin's, as emptying the Trash is), never a run's alone. One that moves to the Trash with no
    approval before it is said too, under a trigger that fires on its own."""
    definition = definition or {}
    ttype = (definition.get("trigger") or {}).get("type", "event")
    issues, asked, admin_asked = [], False, False
    for _list_key, _where, i, _path, step in iter_steps(definition, ("actions",)):
        if step.get("kind") == "approval":
            asked, admin_asked = True, admin_asked or step.get("approvers") == "admin"
        if step.get("kind") != "delete_entries":
            continue
        mode = step.get("mode") or "preview"
        if mode == "permanent" and not admin_asked:
            message = "This step deletes entries for good with no approval for admins before it: add an approval step with approvers admin first."
            issues.append(_issue("error", message, "action", i))
        elif mode == "trash" and not asked and ttype != "manual":
            message = f"This step moves entries to the Trash every time the {_pretty(ttype)} trigger fires, without asking: add an approval first."
            issues.append(_issue("warning", message, "action", i))
    return issues


TEMPLATE_STEPS = {"create_entries_from_template": "create", "apply_template": "apply"}
OWN_ASSET = ("${asset.id}", "${asset.slug}")


def _only_the_events_picture(definition: dict, step: dict) -> bool:
    """A create_entries_from_template step whose pictures are the event's own one (`assets: ["${asset.id}"]`, under an
    event trigger with no target sweep): one entry for the picture the event is about, as an entry step's create makes
    one for its event. Nothing gathers more, so there is no batch for anyone to look over first."""
    ttype = (definition.get("trigger") or {}).get("type", "event")
    if ttype != "event" or isinstance(definition.get("target"), dict) or step.get("kind") != "create_entries_from_template":
        return False
    assets = step.get("assets")
    items = assets if isinstance(assets, list) else [assets]
    return len(items) == 1 and isinstance(items[0], str) and items[0].strip() in OWN_ASSET


def unasked_template_issues(definition: dict | None) -> list[dict]:
    """A create_entries_from_template / apply_template step that writes (mode create / apply) with no approval before it:
    said when `replace` overwrites what entries already have, and when a trigger that fires on its own would make or
    change entries each time without anyone looking at the preview. Not said for the one entry an event's own picture
    becomes (a picture drop zone: `assets: ["${asset.id}"]` under an event trigger, without `replace`)."""
    definition = definition or {}
    ttype = (definition.get("trigger") or {}).get("type", "event")
    issues, asked = [], False
    for _list_key, _where, i, _path, step in iter_steps(definition, ("actions",)):
        if step.get("kind") == "approval":
            asked = True
        doing = TEMPLATE_STEPS.get(step.get("kind"))
        if doing is None or (step.get("mode") or "preview") != doing or asked:
            continue
        if step.get("replace"):
            message = "This step replaces what entries already have, without asking: add an approval after the preview step."
            issues.append(_issue("warning", message, "action", i))
        elif ttype != "manual" and not _only_the_events_picture(definition, step):
            message = f"This step makes or fills entries every time the {_pretty(ttype)} trigger fires, without asking: add an approval first."
            issues.append(_issue("warning", message, "action", i))
    return issues


def _condition_fields(cond) -> list[str]:
    """Every leaf `field` in a condition or condition list (groups nest)."""
    return [str(leaf["field"]) for _, leaf in condition_leaves(cond) if leaf.get("field")]


def when_issues(definition: dict | None) -> list[dict]:
    """A step's `when` that reads a step which hasn't run by then (a later one, an unknown id, `previous` on the first
    step): it is never true the way it reads — that step is always skipped. Warnings."""
    issues: list[dict] = []
    main = [a for a in (definition or {}).get("actions") or [] if isinstance(a, dict)]
    for where in ("actions", "on_failure"):
        # on_failure steps run after the main ones stopped: any of those may have run (its output, or None).
        seen: set[str] = set() if where == "actions" else {str(i) for i in range(len(main))} | {str(a["id"]) for a in main if a.get("id")}
        for i, step in enumerate((definition or {}).get(where) or []):
            if not isinstance(step, dict):
                continue
            for field in _condition_fields(step.get("when")):
                parts = field.split(".")
                if parts[0] == "steps" and (len(parts) < 2 or parts[1] not in seen):
                    name = parts[1] if len(parts) > 1 else "?"
                    issues.append(_issue("warning", f"Its `when` reads steps.{name}, which hasn't run by step {i + 1}.", where, i))
                elif parts[0] == "previous" and i == 0 and where == "actions":
                    issues.append(_issue("warning", "The first step's `when` reads `previous`, which is empty then.", where, i))
            # A step inside a repeat or a parallel branch may also read the ones listed before it in there.
            held = set(seen)
            for path, inner in inner_steps(step):
                for field in _condition_fields(inner.get("when")):
                    parts = field.split(".")
                    if parts[0] == "steps" and (len(parts) < 2 or parts[1] not in held):
                        name = parts[1] if len(parts) > 1 else "?"
                        issue = _issue("warning", f"Its `when` reads steps.{name}, which hasn't run by then.", where, i)
                        issues.append({**issue, "path": f"{where if where != 'action' else 'actions'}[{i}].{path}.when"})
                if inner.get("id"):
                    held.add(str(inner["id"]))
            seen.add(str(i))
            if step.get("id"):
                seen.add(str(step["id"]))
    return issues


def unattended_trash_issues(definition: dict | None) -> list[dict]:
    """A Move to Trash step over a whole target under a trigger that fires on its own: one wrong filter trashes every
    match on every run, with nobody asked (the agent's trash tools always ask first). Advisory — sometimes that is the
    point — but said out loud in the editor and to the agent."""
    from .selector import MAX_TARGET_ENTITIES

    definition = definition or {}
    target = definition.get("target")
    ttype = (definition.get("trigger") or {}).get("type", "event")
    if ttype == "manual" or not isinstance(target, dict):
        return []
    noun = {"entry": "entries", "asset": "assets", "resource": "resources"}.get(target.get("entity") or "entry", "items")
    named = ("entity_slug", "entity_id", "entity_query")  # a step that names its own one item isn't the target sweep
    return [
        _issue(
            "warning",
            f"This step moves up to {MAX_TARGET_ENTITIES} {noun} to the Trash every time the {_pretty(ttype)} trigger fires, "
            "without asking. Make the trigger Manual (preview, then run it) unless it is meant to run on its own, and keep "
            "the query narrow.",
            "action",
            i,
        )
        for _list_key, _where, i, _path, step in iter_steps(definition, ("actions",))
        if step.get("kind") == "entry" and step.get("op") == "trash" and not any(step.get(k) for k in named)
    ]


def _needs_an_entry(act: dict) -> bool:
    """Whether the step acts on an existing entry. Creating one doesn't; nor does a custom AI step that reads only its
    prompt (`see` set, without "item") — an incoming webhook's run can summarise its payload into a new entry."""
    if act.get("kind") == "entry" and act.get("op") == "create":
        return False
    see = act.get("see")
    return not (act.get("kind") == "operation" and act.get("op") == "custom" and isinstance(see, list) and "item" not in see)


def _step_issues(act, i: int, where: str, ttype: str, has_entry: bool, subject: str = "entry") -> list[dict]:
    """Advisory issues for one step (of `actions` or `on_failure`)."""
    issues: list[dict] = []
    if not isinstance(act, dict):
        return issues
    kind = act.get("kind")
    # An AI `operation` or an `entry` action operates on an entity — both default to the run's subject
    # ($event.entry_id, or an asset/resource target's or event's item). Under a trigger with no entry (and
    # no target selector), that resolves to nothing unless the author targets one from the payload, by slug
    # (entity_slug — preferred, human-readable), by id (entity_id), or by a run-time lookup (entity_query,
    # entry actions).
    targets_own_entry = any(act.get(k) for k in ("entity_slug", "entity_id", "entity_query"))
    if kind in ("operation", "entry") and not has_entry and subject == "entry" and not targets_own_entry and _needs_an_entry(act):
        what = act.get("op", kind)
        issues.append(
            _issue(
                "warning",
                f"Step “{what}” runs on an entry, but this {_pretty(ttype)} trigger has none. "
                "Point it at one with entity_slug (e.g. $event.payload.entry_slug) or entity_query, "
                "add a Run-on target, or use an entry trigger.",
                where,
                i,
            )
        )
    # What the step would fail for at run time: say so while editing.
    missing = missing_entry_value(act) if kind == "entry" else None
    if missing == "collection_slug":
        message = f"Step “{act.get('op')}” needs a target collection — set collection_slug (e.g. 'featured' or $event.payload.collection_slug)."
        issues.append(_issue("warning", message, where, i))
    elif missing == "asset":
        issues.append(_issue("warning", "Step “Attach asset” needs `asset`: the asset's id or slug.", where, i))
    elif missing:
        title = {"metadata": "Set metadata", "data": "Set fields"}[missing]
        issues.append(_issue("warning", f"Step “{title}” has nothing to set — add a field and its value, or remove the step.", where, i))
    for _, inner in inner_steps(act):  # its inner steps get the same checks, reported at the repeat / parallel step
        issues.extend(_step_issues(inner, i, where, ttype, has_entry, subject))
    return issues


def missing_entry_value(step: dict) -> str | None:
    """The key an entry step's op cannot run without and doesn't have (the one rule behind the editor's warning and a
    drafted workflow's error; actions/entry.py still refuses at run time)."""
    op = step.get("op")
    if op in ("add_to_collection", "remove_from_collection"):
        return None if step.get("collection_slug") or step.get("collection_id") else "collection_slug"
    key = {"set_metadata": "metadata", "set_data": "data", "attach_asset": "asset"}.get(op)
    return key if key and not step.get(key) else None


def inner_steps(act) -> list[tuple[str, dict]]:
    """The steps a repeat step or a parallel step's branches hold, in order, each with its path inside the step
    (``steps[0]``, ``branches[1].steps[0]``) — none for any other step."""
    if not isinstance(act, dict):
        return []
    if act.get("kind") == "repeat":
        held = [(f"steps[{j}]", s) for j, s in enumerate(act.get("steps") or [])]
    elif act.get("kind") == "parallel":
        held = [
            (f"branches[{b}].steps[{j}]", s)
            for b, branch in enumerate(act.get("branches") or [])
            if isinstance(branch, dict)
            for j, s in enumerate(branch.get("steps") or [])
        ]
    else:
        return []
    return [(path, s) for path, s in held if isinstance(s, dict)]


def iter_steps(definition: dict | None, keys: tuple[str, ...] = ("actions", "on_failure")):
    """(list_key, where, index, path, step) for every step in run order, the ones a repeat or parallel step holds
    included (with the outer step's index). Every check that looks for a kind of step walks this."""
    for list_key in keys:
        where = "action" if list_key == "actions" else list_key
        for i, step in enumerate((definition or {}).get(list_key) or []):
            if not isinstance(step, dict):
                continue
            yield list_key, where, i, f"{list_key}[{i}]", step
            for path, inner in inner_steps(step):
                yield list_key, where, i, f"{list_key}[{i}].{path}", inner


# ── Template variables ──────────────────────────────────────────────────────────────────────────
# `${…}` reads a value out of the run's context; a word that is not in it reads as nothing (an empty string in text), so a typo
# (`${inputs.quality}` for `${input.quality}`) does not fail: it quietly sends nothing. These name it while the workflow is edited.
# Warnings only, and only for what can be told from the definition itself: the first word, a manual run's input names, a step's id.

# Roots a step can read besides the documented namespaces (run_context.TEMPLATE_NAMESPACES): the engine's own depth counter.
_INTERNAL_ROOTS = frozenset({"depth"})


def _template_strings(value: Any):
    """Every string inside a step (or target), without the steps a repeat or parallel step holds: those are walked on their own."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, inner in value.items():
            if key in ("steps", "branches") and isinstance(inner, list):
                continue
            yield from _template_strings(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _template_strings(inner)


def variable_issues(definition: dict | None) -> list[dict]:
    """A warning for each `${…}` in a step or target that cannot read anything: its first word is not one a workflow has, it names an
    input a manual trigger does not declare, or a step id no step has. Each says what it probably meant."""
    import difflib

    from .filters import split_expression
    from .matcher import _BRACED
    from .run_context import TEMPLATE_NAMESPACES

    definition = definition or {}
    steps = list(iter_steps(definition))
    ids = {str(step["id"]) for *_, step in steps if step.get("id") not in (None, "")}
    loop_names = {str(step.get("as") or "item") for *_, step in steps if step.get("kind") == "repeat"}
    roots = set(TEMPLATE_NAMESPACES) | _INTERNAL_ROOTS | loop_names
    declared = run_inputs(definition)
    input_names = {str(i["name"]) for i in declared if i.get("name")}

    def guess(word: str, choices) -> str:
        close = difflib.get_close_matches(word, sorted(choices), n=1, cutoff=0.6)
        return f" Did you mean “{close[0]}”?" if close else ""

    def problem(path: str, optional: bool) -> str | None:
        head, _, rest = path.partition(".")
        if head not in roots:
            hint = guess(head, roots) or " It can read: " + ", ".join(sorted(TEMPLATE_NAMESPACES)) + "."
            return f"starts with “{head}”, which a workflow can't read.{hint}"
        name = rest.partition(".")[0]
        if optional:  # `|default:…` says the author expects it may be missing: a hidden input an API caller passes, a step that may not have run
            return None
        if head == "input" and declared and name and name not in input_names:
            return f"names the input “{name}”, which this workflow's trigger doesn't ask for.{guess(name, input_names)}"
        if head == "steps" and name and not name.isdigit() and name not in ids:
            return f"names the step “{name}”, but no step has that id.{guess(name, ids)}"
        return None

    issues: list[dict] = []
    seen: set[tuple[str, str]] = set()
    scanned = [(where, i, path, step) for _key, where, i, path, step in steps]
    if isinstance(definition.get("target"), dict):
        scanned.append(("target", None, "target", definition["target"]))
    for where, i, path, step in scanned:
        for text in _template_strings(step):
            if "${" not in text:
                continue
            for match in _BRACED.finditer(text):
                expression = match.group(1).strip()
                path_part, *filters = split_expression(expression)
                said = problem(path_part, any(f.startswith("default") for f in filters))
                if said is None or (path, expression) in seen:
                    continue
                seen.add((path, expression))
                issues.append({**_issue("warning", f"“${{{expression}}}” {said}", where, i), "path": path})
    return issues


# ── Queries and item targets ─────────────────────────────────────────────────
# A target's query (and an entry step's entity_query) is a flat object of that entity's keys — the shared
# entry query (services/entries/query.py) or the asset/resource query (services/item_query.py). Both ignore
# a key they don't know, so a wrong key or a shape nothing reads (`where` on a resource, `{"status": {"op": …}}`)
# silently widens or empties the selection; these name it instead. ERROR-level issues with their path.

# Example queries the messages show, so a wrong shape is answered with the right one.
QUERY_EXAMPLES: dict[str, str] = {
    "entry": '{"entry_type": "recipe", "status": "published"}',
    "asset": '{"asset_type": "image", "unattached": true}',
    "resource": '{"resource_type": "supplier", "tags": ["wool"]}',
}


def query_keys(entity: str) -> tuple[str, ...]:
    """Every key a query of `entity` understands."""
    if entity == "entry":
        from marvin.services.entries.query import SPEC_KEYS

        return SPEC_KEYS
    from marvin.services.item_query import KEYS

    return KEYS[entity]


def close_options(value: str, options: list[str] | tuple[str, ...], limit: int = 12) -> str:
    """The valid options, the ones sharing a word with `value` first, capped."""
    words = set(str(value).replace("-", "_").split("_"))
    ranked = sorted(options, key=lambda o: (not words & set(o.replace("-", "_").split("_")), o))
    shown = ranked[:limit]
    more = f" (+{len(options) - limit} more)" if len(options) > limit else ""
    return ", ".join(shown) + more if shown else "(none in this workspace)"


def query_issues(definition: dict | None) -> list[dict]:
    """Keys and shapes a target's query or an entry step's entity_query would not read, per entity."""
    definition = definition or {}
    issues: list[dict] = []
    target = definition.get("target")
    if isinstance(target, dict) and isinstance(target.get("query"), dict) and target.get("entity", "entry") in ("entry", *ITEM_KINDS):
        issues += _one_query_issues(target["query"], target.get("entity") or "entry", "target.query", "target")
    for _list_key, where, _i, path, step in iter_steps(definition):
        if step.get("kind") == "entry" and isinstance(step.get("entity_query"), dict):
            # An entity_query on an asset/resource step is refused by the definition model; its keys are still
            # read against that kind here, so a query written for a resource is answered in resource terms.
            kind = step.get("entity_type") if step.get("entity_type") in ITEM_KINDS else "entry"
            issues += _one_query_issues(step["entity_query"], kind, f"{path}.entity_query", where)
        elif step.get("kind") == "delete_entries" and isinstance(step.get("query"), dict):
            issues += _one_query_issues(step["query"], "entry", f"{path}.query", where)
        elif step.get("kind") == "collect" and isinstance(step.get("query"), dict):
            kind = step.get("entity") if step.get("entity") in ("entry", *ITEM_KINDS) else "entry"
            issues += _one_query_issues(step["query"], kind, f"{path}.query", where)
    return issues


def _one_query_issues(query: dict, entity: str, path: str, where: str) -> list[dict]:
    from marvin.services.entries.query import WHERE_OPS

    keys = query_keys(entity)
    flat = f"A query is a flat object of keys, e.g. {QUERY_EXAMPLES[entity]}."
    issues: list[dict] = []

    def bad(key: str, message: str) -> None:
        issues.append({"level": "error", "message": message, "where": where, "path": f"{path}.{key}"})

    for key, value in query.items():
        if key not in keys:
            hint = ""
            if entity != "entry" and key in ("where", "status", "statuses", "publish_status"):
                article = "An" if entity == "asset" else "A"
                hint = f" {article} {entity} has no publish status and no `where`: it is in the Trash (`trashed: true`) or it is not."
            bad(key, f"“{key}” is not an {entity} query key.{hint} {flat} Keys: {close_options(key, keys)}.")
        elif key == "where":
            for row in value if isinstance(value, list) else [None]:
                if not isinstance(row, dict) or not row.get("field"):
                    shape = '[{"field": "<field key>", "op": "eq", "value": …}]'
                    bad(key, f"`where` is a list of comparisons: {shape}; ops: {', '.join(WHERE_OPS)}.")
                    break
                if row.get("op", "eq") not in WHERE_OPS:
                    bad(key, f"“{row.get('op')}” is not a `where` op. Ops: {', '.join(WHERE_OPS)}.")
                    break
        elif isinstance(value, dict) and key not in ("fields", "data", "metadata", "sort"):
            comparisons = " Comparisons go in `where` (entries only)." if entity == "entry" else ""
            bad(key, f'“{key}” takes a value (or a list of values), not an object: {{"{key}": "…"}}. A query has no operators.{comparisons}')
    return issues


def item_target_issues(definition: dict | None) -> list[dict]:
    """Steps that cannot act on an asset/resource target's rows: an entry-only op without an entry of its own
    (named by entity_slug / entity_id / entity_query), an entry event emitted with no entry in context, or an
    entity_type naming the other kind of item with nothing to find it by."""
    definition = definition or {}
    kind = subject_of(definition)
    target = definition.get("target")
    if kind not in ITEM_KINDS or not isinstance(target, dict) or target.get("entity") != kind:
        return []
    from .actions.entry import ITEM_OPS

    ttype = (definition.get("trigger") or {}).get("type", "event")
    has_entry = ttype in _ENTRY_TRIGGERS or has_entry_input(definition)
    issues: list[dict] = []
    for _list_key, where, _i, path, step in iter_steps(definition):
        names_one = any(step.get(k) for k in ("entity_slug", "entity_id", "entity_query"))
        if step.get("kind") == "entry":
            op, etype = step.get("op"), step.get("entity_type")
            if op not in ITEM_OPS and not names_one:
                issues.append(
                    {
                        "level": "error",
                        "where": where,
                        "path": f"{path}.op",
                        "message": f"“{op}” acts on entries, but this workflow runs on {kind}s: only {' and '.join(ITEM_OPS)} act on each "
                        f"{kind}. Point an entry op at an entry with entity_slug or entity_query, or target entries instead.",
                    }
                )
            elif etype and etype != kind and not names_one:
                issues.append(
                    {
                        "level": "error",
                        "where": where,
                        "path": f"{path}.entity_type",
                        "message": f"This workflow runs on {kind}s, so the step acts on each {kind} — drop entity_type, or name the "
                        f"{etype} with entity_slug or entity_id.",
                    }
                )
        elif step.get("kind") == "emit_event" and not has_entry and not step.get("entity_id") and _entry_event(step.get("event")):
            issues.append(
                {
                    "level": "error",
                    "where": where,
                    "path": f"{path}.event",
                    "message": f"“{step.get('event')}” is about an entry, but this workflow runs on {kind}s with no entry in context — "
                    "set entity_id, or emit a site event.",
                }
            )
    return issues


def _entry_event(name) -> bool:
    return str(name or "").startswith("entry_")


def _pretty(trigger_type: str) -> str:
    return {"incoming_webhook": "incoming-webhook", "on_error": "on-error"}.get(trigger_type, trigger_type)


# ── Structural validation (from the Pydantic source of truth) ─────────────────
# validate_definition (above) is advisory/semantic: "this is coherent but won't match anything".
# structural_issues is the shape gate: "this isn't a well-formed definition at all" (unknown action
# kind, missing required field, wrong type). It's derived entirely from AutomationDefinition, so the
# models are the single source of truth — and the write path gates on it (create/update 422).

_WHERE_BY_HEAD = {"actions": "action", "on_failure": "on_failure", "conditions": "condition", "trigger": "trigger"}


def issue_path(loc: tuple[Any, ...], data: Any) -> str:
    """A Pydantic error location as the path an author reads — ``actions[0].op`` rather than
    ``actions.0.entry.op``. A discriminated union puts the branch's tag (``entry``) or a union member's
    type name (``list[Condition]``) in the location; those aren't keys of the definition, so a segment is
    kept only while it walks the data — or when it is the last one (a missing required field)."""
    parts: list[str] = []
    cur = data
    for i, seg in enumerate(loc):
        if isinstance(seg, int) and isinstance(cur, list) and 0 <= seg < len(cur):
            parts.append(f"[{seg}]")
            cur = cur[seg]
        elif isinstance(cur, dict) and seg in cur:
            parts.append(f".{seg}" if parts else str(seg))
            cur = cur[seg]
        elif i == len(loc) - 1 and isinstance(seg, str) and seg.isidentifier() and seg[:1].islower():
            parts.append(f".{seg}" if parts else seg)
    return "".join(parts)


def _structural_issue(err: dict, definition: Any = None) -> dict:
    """Map one Pydantic error to the {level, message, where, index?, path} issue shape used everywhere."""
    loc: tuple[Any, ...] = err.get("loc", ()) or ()
    where = _WHERE_BY_HEAD.get(loc[0], "trigger") if loc else "trigger"
    index = loc[1] if len(loc) > 1 and isinstance(loc[1], int) else None
    path = ".".join(str(p) for p in loc)
    msg = err.get("msg", "invalid")
    issue: dict[str, Any] = {"level": "error", "message": f"{path}: {msg}" if path else msg, "where": where}
    if index is not None:
        issue["index"] = index
    issue["path"] = issue_path(loc, definition)
    return issue


def structural_issues(definition: dict | None) -> list[dict]:
    """Shape errors from the Pydantic definition model, as ERROR-level issues (same shape as
    ``validate_definition``'s warnings). Empty list = the definition is structurally well-formed."""
    from pydantic import ValidationError

    from marvin.schemas.group.automation_definition import AutomationDefinition

    try:
        AutomationDefinition.model_validate(definition or {})
        return []
    except ValidationError as e:
        return [_structural_issue(err, definition) for err in e.errors() if not _other_branch(err.get("loc", ()), definition)]


def _other_branch(loc: tuple[Any, ...], data: Any) -> bool:
    """An error from the union member the value plainly isn't — `conditions` takes a list or a single
    group, and a list's error under the single-group member (or the reverse) only adds noise."""
    cur = data
    for seg in loc:
        if isinstance(seg, str) and not (isinstance(cur, dict) and seg in cur) and ("[" in seg or seg[:1].isupper()):
            return seg.startswith("list[") != isinstance(cur, list)
        if isinstance(cur, dict) and seg in cur:
            cur = cur[seg]
        elif isinstance(seg, int) and isinstance(cur, list) and 0 <= seg < len(cur):
            cur = cur[seg]
    return False


def unknown_key_issues(definition: dict | None) -> list[dict]:
    """Keys the definition model doesn't declare, as ERROR-level issues with their path.

    The models allow extra keys (`extra="allow"`) so a forward-compatible definition still saves through
    the API, and nothing reads them: a step written as ``{"type": "find_entries"}`` or a top-level
    ``"steps"`` list is silently ignored. Hand-written JSON may want that leniency; an agent drafting a
    workflow does not — an unknown key there is an invented shape — so the agent's draft path checks this
    on top of :func:`structural_issues`. Read off the validated models (``model_extra``), so it follows
    the models. Only for a structurally valid definition; call :func:`structural_issues` first."""
    from pydantic import BaseModel, ValidationError

    from marvin.schemas.group.automation_definition import AutomationDefinition

    try:
        model = AutomationDefinition.model_validate(definition or {})
    except ValidationError:
        return []

    issues: list[dict] = []

    def walk(node: Any, path: str) -> None:
        if isinstance(node, list):
            for i, item in enumerate(node):
                walk(item, f"{path}[{i}]")
            return
        if not isinstance(node, BaseModel):
            return
        fields = {f.alias or name: name for name, f in type(node).model_fields.items()}  # key as written → attribute
        for key in node.model_extra or {}:
            head = (path or key).split("[")[0].split(".")[0]
            issues.append(
                {
                    "level": "error",
                    "message": f"“{key}” is not a field here, so it would be ignored. Fields: {', '.join(sorted(fields))}.",
                    "where": _WHERE_BY_HEAD.get(head, "definition"),
                    "path": f"{path}.{key}" if path else key,
                }
            )
        for key, attr in fields.items():
            walk(getattr(node, attr), f"{path}.{key}" if path else key)

    walk(model, "")
    return issues
