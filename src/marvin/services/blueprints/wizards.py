"""Wizards: a package's guided, multi-page setups, shipped as plain data.

A wizard is a list of steps that walks a person through making content, e.g. Screenplay Studio's "narrate a story": pick or create a
world, then a story, upload a script, cast the characters. Core knows nothing about stories: it only knows how to draw the five kinds of
step below and to carry a *context* from one step to the next (the slug of the world chosen, the story created). A package supplies the
definition; nothing in it is code, it names entry types and fields by slug and reads the context as ``${name}``.

Steps (each has ``id``, ``title`` and optional ``help`` and ``when``):

- ``option``: pick one of a few labelled values (``options: [{value, label}]``); sets the context key ``as``. Only there to branch on.
  ``optional`` lets the person skip it: nothing is set, the steps after it are not held back, and the ones that ``when`` an answer stay hidden.
  With ``templates`` (an entry type's slug) in place of ``options`` the choices are that type's templates, as the workspace has them
  now (services/entries/templates.py), drawn as cards with each one's name and what it is for; ``as`` is set to the template's slug, for
  a run step to hand its workflow (``inputs: {template: "${template}"}``).
- ``choose``: pick an entry of ``entry_type`` (or create one), sets the context key ``as`` to its slug. ``scope`` ({field: "${key}"})
  narrows the list to entries whose field holds an earlier choice; ``create`` ({fields: [...], data: {field: "${key}" | literal}}) lets
  the person make a new one, arriving with ``data`` filled in; ``optional`` lets them skip it. ``create.upload`` ({field, accept?}) makes
  the new one from a file: the picture (or sound) goes into the asset ``field`` and the entry is named for what the person typed, or for
  the file when they typed nothing, so a wizard can start from "upload, or choose one".
  ``multiple: true`` makes it a multi-select: the cards get a checkbox each, "Select all on this page" and "Clear", and Continue sets
  ``as`` to the LIST of what was picked: the slugs (of entries) or ids (of assets) joined with commas, at most the frontend's
  ``MAX_PICKS`` (frontend/src/lib/wizard.ts). The cards come a page at a time and the picks ride in
  the address, so they survive a page move and going back and forth between steps. A list
  key is no single entry: a run step's ``inputs`` and a review check's query may use ``${key}`` (an entry query's ``entries`` takes the
  comma-separated text), and ``selection: key`` on any later step shows the picks as cards; a scope, ``create.data``, ``entry``,
  ``parent``, ``show`` and the like may not. Instead of ``entry_type`` (with ``scope``, ``picture``, ``subtitle``, ``sort``) a multi-select
  may pick the workspace's assets: ``assets`` holds the Assets library's filters (``ASSET_FILTERS``: ``asset_type``, ``tag``,
  ``collection``, ``q``, ``origin``, ``unattached``, and ``unused``: true for the files no entry uses yet). It cannot ``create``.
- ``form``: edit some ``fields`` of the entry in context key ``entry``.
- ``upload``: a file for the entry in context key ``entry``. ``mode: "asset"`` stores it as an asset in ``field``; ``mode: "text"``
  reads it as text into ``field`` (a script, a beat sheet). ``accept`` lists extensions. A ``field`` that takes turns with another
  (``exclusive_with``) is refused, before anything is uploaded, while the other holds something: the page says which to empty.
- ``list``: the entries of ``entry_type`` whose ``parent_field`` holds context key ``parent``, with the ``columns`` editable in place and
  ``add`` to make another. Without ``parent`` and ``parent_field`` it lists the entries of ``entry_type`` that meet ``where`` (or
  ``or_where``) instead, as cards a page at a time with a search, and edits only its ``columns`` on them (and ``check``); it makes
  nothing. ``flags``, ``check``, ``facet``, ``fill``, ``picture`` and ``subtitle`` are in ``_check_scoped_list``.
- ``gallery``: the entries of ``entry_type`` as picture cards (a troupe of actors, a story's cast), scoped like a list (``parent_field`` holds
  context key ``parent``; both or neither), and ``where`` (plain conditions, as a scoped list's) keeps only the cards that meet it: a
  story's sounds of kind ambience. ``picture`` is the asset field shown, ``audio`` an asset field played from the card, ``subtitle``
  a field under the name, ``badges`` fields shown as pills. Actions, each optional: ``add`` ({fields, data?}: a form), ``upload`` ({field,
  accept?, template?}: a file becomes a new entry, named for the file; ``accept`` is the file input's accept, ``image/*`` unless it says,
  e.g., ``audio/*``; ``template``, one of the type's templates, makes the entry with it, picture preset and all), ``generate`` ({workflow,
  inputs, button, prompt?: {name, label}}: a run, as a run step, with a text the person types).
  ``card_actions`` (1 to 4 buttons on each card: ``{label, set: {field: value}, when?, file?}``) change the card's entry; with ``file`` ({field,
  accept?, assets?}) the button first asks for a file, an upload or, with ``assets`` true, one of the workspace's assets that fits ``accept``, puts
  it in the asset field ``file.field`` and then sets the ``set`` fields. ``add.file`` takes ``assets`` the same way: choose a file already there
  instead of uploading one. An ``add.buttons`` item with ``skip_required`` true is not stopped by the form's required fields (the browser's check is
  skipped; the entry still needs a name): a button that saves a person's own file needs no description of how to make one.
- ``run``: a button that starts the workflow ``workflow`` (by slug, one the same package brings) with ``inputs`` ({name: "${key}" | literal}),
  e.g. cutting the beats of a script once it is uploaded. ``requires`` ({entry, field}) keeps the button off until that field holds something.
  A workflow that is off is never turned on from here: the page says so. When the workflow starts by gathering entries (a ``collect``),
  the step lists them above the button, from the workflow itself, and ``button`` may say ``${count}``; ``audio``, ``badges``, ``subtitle``,
  ``empty`` (nothing to do), ``left_out`` (why some are not in it) and ``report`` (a field the run writes, shown after) are in
  ``_check_run_list``. Every run step but the last can be passed without running.
  ``paid`` (on a run step, a gallery's ``generate``, a ``card_actions`` item or an ``add.buttons`` item) says the action sends to an
  outside service that charges for it: the page says so before anything goes, shows the text that will be sent, warns when a field it
  needs is empty and keeps the button apart from an add form's own buttons (``_check_paid``).
- ``review``: ``checks``, each ``{label, query, op, value, step?}``: the query (entry-query spec: ``entry_type``, ``fields``, ``where``…) is
  counted and compared (``gt gte eq lte lt``) to a number; ``step`` names the step that makes it, linked when it fails. All passing means
  the wizard is done.

A pick, a list or a gallery may keep only the entries another type points at, or none does (``only_with`` / ``only_without``:
``{entry_type, field, scope?}``, a beat that has lines; ``_check_only``).

Any step that can come up with nothing to show (a pick, a list, a gallery, a run) says why and where to go: ``empty`` is its line
(a plain default otherwise) and ``empty_next`` the place it points to, an earlier step or a path in the app (``_check_empty``). A run
step whose ``requires`` is not met names the earlier step that fills the field (a form that shows it, an upload into it, a run whose
``report`` is it), or the entry's own page when no step does.

Any step may point at a step of another setup (``see_also``, at most three: ``{label, setup, step?, carry?, text?}``), under its help:
"Make or upload music and ambience: Sounds for a story". The link opens that setup (this package's or another's, found when the page is
drawn: one that is not there shows no link) with the choices ``carry`` names (``{its key: "this setup's key" | "key.field"}``, a field
of the entry chosen here: a story's world), and the way back to this step rides along in the address (``back``), so the other setup
shows "You came from …, step N. Back to it" on every step until the person leaves it (``_check_see_also``).

``next`` ([{text, href?}]) is shown at the end: what to do once the wizard is done, with paths inside the app.
``when`` ({ctx, op: eq|neq|set|unset, value?}) hides a step unless it holds, which is how an upload step follows the option chosen.
Progress is never stored: the context rides in the page's address and each step shows done from what exists.
"""

from __future__ import annotations

import re
from typing import Any

from marvin.services.blueprints.field_keys import FIELD, NAME, SLUG
from marvin.services.entries.query import WHERE_OPS

MAX_STEPS = 40
MAX_NEXT = 6  # lines of "what to do next" at the end
MAX_NEXT_TEXT = 400  # a next line that links to another setup
STEP_KINDS = ("option", "choose", "form", "upload", "list", "gallery", "run", "review")
WHEN_OPS = ("eq", "neq", "set", "unset")
CHECK_OPS = ("gt", "gte", "eq", "lte", "lt")
UPLOAD_MODES = ("asset", "text")

# A file input's accept: MIME patterns (audio/*, image/png) or extensions (.webp), comma-separated.
_ACCEPT_PART = r"(?:[a-z]+/(?:\*|[a-z0-9.+-]+)|\.[a-z0-9]{1,10})"
_ACCEPT = re.compile(rf"^\s*{_ACCEPT_PART}(?:\s*,\s*{_ACCEPT_PART})*\s*$", re.IGNORECASE)
MAX_SHOWN = 8
MAX_SHOW_EMPTY = 80  # what an empty field of a show card reads as
MAX_PREFILL = 12
MAX_WORKING = 6  # status values a gallery watches as being made (queued, redo)
MAX_WORKING_LINE = 160  # a card's line while it is being made
MAX_APPROVE = 6  # workflows whose approvals a gallery shows: a sound's two ways to be made, by its button and by its event, and music's
MAX_SCRIPT = 3  # fields of the add form the recorder shows to read from
MAX_BUTTON_WHEN = 3  # conditions on an entry's button (`button.when`)
# Address parameters the page uses for itself: never a context key (``back`` is the way back to another setup's step, ``see_also``).
RESERVED_KEYS = ("step", "notice", "run", "page", "per", "q", "filter", "facet", "back")
# The Assets library's filters a multi-select step over assets may use (GET /api/platform/assets takes them as they are).
ASSET_FILTERS = ("q", "asset_type", "tag", "collection", "unattached", "unused", "origin")
_STEP_ID = re.compile(r"^[a-z][a-z0-9_-]{0,39}$")
_REF = re.compile(r"\$\{([^}]*)\}")
_EXT = re.compile(r"^\.[a-z0-9]{1,10}$")


def _is_field(value: Any) -> bool:
    return isinstance(value, str) and bool(FIELD.match(value))


def _is_condition_field(value: Any) -> bool:
    """A field key a condition may test: the entry's own, or ``metadata.<key>``."""
    return _is_field(value) or (isinstance(value, str) and value.startswith("metadata.") and _is_field(value.removeprefix("metadata.")))


def _refs(value: Any) -> list[str]:
    """Every ``${name}`` inside a string, list or dict value."""
    if isinstance(value, str):
        return _REF.findall(value)
    if isinstance(value, list):
        return [r for item in value for r in _refs(item)]
    if isinstance(value, dict):
        return [r for item in value.values() for r in _refs(item)]
    return []


def _keys(value: Any, what: str) -> str | None:
    if not isinstance(value, list) or not value or not all(isinstance(k, str) and FIELD.match(k) for k in value):
        return f"{what} must be a non-empty list of field keys"
    return None


def payload_problem(payload: dict, slug: str) -> str | None:
    """Why this wizard payload is not acceptable (None when it is). Pure: it looks at the definition alone, never at the workspace, so a
    package installs even before its entry types exist; a missing type is the wizard page's message to give."""
    title = payload.get("title")
    if not isinstance(title, str) or not title.strip():
        return f"wizard {slug!r} needs a title"
    steps = payload.get("steps")
    if not isinstance(steps, list) or not steps:
        return f"wizard {slug!r} needs at least one step"
    if len(steps) > MAX_STEPS:
        return f"wizard {slug!r} has more than {MAX_STEPS} steps"
    known: set[str] = set()  # context keys set by an earlier step
    entries: set[str] = set()  # the ones a single `choose` set: the only keys that name an entry
    lists: set[str] = set()  # the ones a multi-select `choose` set: a list of picks, never one entry
    seen: set[str] = set()
    for n, step in enumerate(steps, 1):
        if not isinstance(step, dict):
            return f"step {n} of wizard {slug!r} is not an object"
        sid = step.get("id")
        label = f"step {sid!r} of wizard {slug!r}"
        if not isinstance(sid, str) or not _STEP_ID.match(sid):
            return f"step {n} of wizard {slug!r} needs an id of lowercase letters, digits, - or _"
        if sid in seen:
            return f"{label} is used twice"
        seen.add(sid)
        if not isinstance(step.get("title"), str) or not step["title"].strip():
            return f"{label} needs a title"
        kind = step.get("kind")
        if kind not in STEP_KINDS:
            return f"{label} has kind {kind!r}; it must be one of {', '.join(STEP_KINDS)}"
        if (
            (problem := _check_when(step.get("when"), known, label))
            or (problem := _check_step(step, kind, known, entries, label, seen - {sid}, lists))
            or (problem := _check_show(step.get("show"), entries, label))
            or (problem := _check_selection(step.get("selection"), lists, label))
            or (problem := _check_empty(step, seen - {sid}, label, _own_keys(step, kind, known, entries)))
            or (problem := _check_see_also(step.get("see_also"), _own_keys(step, kind, known, entries), label))
        ):
            return problem
        if kind in ("option", "choose"):
            known.add(step["as"])
        if kind == "choose":
            (lists if step.get("multiple") is True else entries).add(step["as"])
    return (
        _check_next(payload.get("next"), slug, (known, entries))
        or _check_open(payload.get("open"), entries, slug)
        or _check_again(payload.get("again"), seen, slug)
        or _check_buttons(payload.get("button"), entries, seen, slug)
    )


def _check_again(spec: Any, steps: set[str], slug: str) -> str | None:
    """``again``: the button at the end that goes round once more, ``{label, step}``: ``step`` is where it starts again, with the choices made
    from that step on forgotten and the ones before it kept ("Cast another role" back at the role pick, the world and story still chosen)."""
    if spec is None:
        return None
    if not isinstance(spec, dict) or not isinstance(spec.get("label"), str) or not spec["label"].strip():
        return f"wizard {slug!r}: again is {{label, step}}: the words on the button and the step it goes back to"
    if spec.get("step") not in steps:
        return f"wizard {slug!r}: again.step {spec.get('step')!r} is not a step of it"
    return None


def _check_open(spec: Any, entries: set[str], slug: str) -> str | None:
    """``open``: the button at the end that opens what was made, ``{entry, label, view?}``; the entry is a key a choose step set. ``view`` is
    the slug of a view (the same package's) the entry opens in, instead of its edit page: a story opens as its timeline."""
    if spec is None:
        return None
    if not isinstance(spec, dict) or not isinstance(spec.get("label"), str) or not spec["label"].strip():
        return f"wizard {slug!r}: open is {{entry, label, view?}}, the button that opens what was made"
    if spec.get("entry") not in entries:
        return f"wizard {slug!r}: open names {spec.get('entry')!r}, which no choose step sets"
    if spec.get("view") is not None and not (isinstance(spec["view"], str) and SLUG.match(spec["view"])):
        return f"wizard {slug!r}: open.view must be the slug of a view"
    return None


MAX_BUTTONS = 3


def _check_buttons(spec: Any, entries: set[str], steps: set[str], slug: str) -> str | None:
    """``button`` is one button, or a list of up to three when the setup is offered on several types of entry (a line's Takes and a story's)."""
    if not isinstance(spec, list):
        return _check_button(spec, entries, steps, slug)
    if not 1 <= len(spec) <= MAX_BUTTONS:
        return f"wizard {slug!r}: button is one button or a list of 1 to {MAX_BUTTONS}"
    for item in spec:
        if item is None:
            return f"wizard {slug!r}: button is one button or a list of 1 to {MAX_BUTTONS}"
        if problem := _check_button(item, entries, steps, slug):
            return problem
    types = [b.get("entry_type") for b in spec if isinstance(b, dict)]
    if len(set(types)) != len(types):
        return f"wizard {slug!r}: two buttons on the same type of entry: give each type one"
    return None


def _check_button(spec: Any, entries: set[str], steps: set[str], slug: str) -> str | None:
    """``button``: a button on the page of an entry of ``entry_type`` that opens this setup on it, ``{entry_type, label, key, step?, also?, when?}``.
    ``key`` is the choose step's context key the entry fills (so that step is already answered), ``step`` the step to open on, and ``also``
    carries more context from the entry's own fields ({context key: field key}), for the choices before ``key`` (a line's story). ``when``
    keeps the button off the entries it does not fit: up to three conditions, all of which must hold, each ``{field, op, value?}`` with
    ``field`` one of the entry's own fields or ``metadata.<path>`` (``metadata.elevenlabs.voice_id``) and ``op`` one of ``eq``, ``neq``
    (with a ``value``), ``set`` or ``unset``: a voice's recording button, ``unset`` on the id an import writes."""
    if spec is None:
        return None
    shape = f"wizard {slug!r}: button is {{entry_type, label, key, step?, also?, when?}}, a button on an entry's page that opens this setup on it"
    if not isinstance(spec, dict) or not isinstance(spec.get("label"), str) or not spec["label"].strip():
        return shape
    if not (isinstance(spec.get("entry_type"), str) and SLUG.match(spec["entry_type"])):
        return f"wizard {slug!r}: button.entry_type must be an entry type's slug"
    if spec.get("key") not in entries:
        return f"wizard {slug!r}: button.key {spec.get('key')!r} is not a key a choose step sets"
    if spec.get("step") is not None and spec["step"] not in steps:
        return f"wizard {slug!r}: button.step {spec.get('step')!r} is not a step of this wizard"
    also = spec.get("also")
    if also is not None:
        if not isinstance(also, dict) or len(also) > 4 or not all(k in entries and k != spec["key"] and _is_field(v) for k, v in also.items()):
            return f'wizard {slug!r}: button.also maps choose-step keys to field keys of the entry, e.g. {{"story": "story"}}'
    return _check_button_when(spec.get("when"), slug)


def _check_button_when(when: Any, slug: str) -> str | None:
    """``button.when``: 1 to ``MAX_BUTTON_WHEN`` conditions on the entry, all of which must hold for the button to show."""
    if when is None:
        return None
    shape = (
        f"wizard {slug!r}: button.when is a list of 1 to {MAX_BUTTON_WHEN} conditions {{field, op, value?}}: field an entry field or "
        f"metadata.<path>, op one of {', '.join(WHEN_OPS)}, and a value with eq and neq"
    )
    if not isinstance(when, list) or not 1 <= len(when) <= MAX_BUTTON_WHEN:
        return shape
    for cond in when:
        if not isinstance(cond, dict) or cond.get("op") not in WHEN_OPS or not _is_entry_path(cond.get("field")):
            return shape
        if (cond["op"] in ("eq", "neq")) != isinstance(cond.get("value"), str):
            return shape  # a value goes with eq and neq, and with nothing else
    return None


def _is_entry_path(value: Any) -> bool:
    """An entry field's key, or ``metadata.`` and a path of keys: what a button's ``when`` reads off the entry."""
    if not isinstance(value, str):
        return False
    head, _, rest = value.partition(".")
    return _is_field(value) or (head == "metadata" and bool(rest) and all(_is_field(part) for part in rest.split(".")))


def _said(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip()) and len(value) <= MAX_SHOW_EMPTY


def _check_show(spec: Any, entries: set[str], label: str) -> str | None:
    """``show`` on any step: a card above it with the chosen entry's own words, ``{entry, fields}``: ``entry`` is a key an earlier choose step
    set and ``fields`` (at most 8) the fields to read out, so someone recording a line sees the line, its direction and the rest."""
    if spec is None:
        return None
    if not isinstance(spec, dict) or spec.get("entry") not in entries:
        return f"{label}: show needs entry, a key an earlier choose step set"
    fields = spec.get("fields")
    if not isinstance(fields, list) or not fields or len(fields) > MAX_SHOWN or not all(_is_field(f) for f in fields):
        return f"{label}: show.fields is a list of 1 to {MAX_SHOWN} field keys"
    # ``empty``: what an empty field reads as, instead of being left out ("All the chapters"): one line for every field, or one per field.
    empty = spec.get("empty")
    if empty is not None and not (_said(empty) or (isinstance(empty, dict) and empty and all(k in fields and _said(v) for k, v in empty.items()))):
        return f"{label}: show.empty is what an empty field reads as: a line (at most {MAX_SHOW_EMPTY} characters), or {{field: line}}"
    return None


MAX_EMPTY = 300
MAX_EMPTY_NEXT = 80
MAX_SEE_ALSO = 3
MAX_SEE_ALSO_LABEL = 80
MAX_SEE_ALSO_TEXT = 200
SEE_ALSO_KEYS = frozenset({"label", "setup", "step", "carry", "text"})


def _own_keys(step: dict, kind: str, known: set[str], entries: set[str]) -> tuple[set[str], set[str]]:
    """The choices a step's ``see_also`` may carry: those made before it and its own (a link on a story pick carries the story once it is
    picked), and of those, the single entries whose fields it may read."""
    own = step.get("as") if kind in ("option", "choose") and isinstance(step.get("as"), str) else None
    single = kind == "choose" and step.get("multiple") is not True
    return known | ({own} if own else set()), entries | ({own} if own and single else set())


def _check_see_also(items: Any, keys: tuple[set[str], set[str]], label: str) -> str | None:
    """``see_also``: links under a step's help to a step of another setup, ``{label, setup, step?, carry?, text?}``. ``setup`` is a slug and
    ``step`` an id, looked up when the page is drawn (the setup may be another package's; one that is not there shows no link), so only
    their shape is checked here. ``carry`` ({its key: "key" | "key.field"}) hands on choices made here, or a field of an entry chosen here."""
    if items is None:
        return None
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_SEE_ALSO:
        return f"{label}: see_also is a list of 1 to {MAX_SEE_ALSO} links to another setup, each {{label, setup, step?, carry?, text?}}"
    for item in items:
        if not isinstance(item, dict):
            return f"{label}: see_also has a link that is not {{label, setup, step?, carry?, text?}}"
        if unknown := sorted(set(item) - SEE_ALSO_KEYS):
            return f"{label}: see_also has unknown keys {', '.join(unknown)}; a link has label, setup, step, carry and text"
        words = item.get("label")
        if not (isinstance(words, str) and words.strip() and len(words) <= MAX_SEE_ALSO_LABEL):
            return f"{label}: see_also.label is the words before the link (at most {MAX_SEE_ALSO_LABEL} characters)"
        if not (isinstance(item.get("setup"), str) and SLUG.match(item["setup"])):
            return f"{label}: see_also.setup is the slug of a guided setup (lowercase letters, digits, - or _)"
        if item.get("step") is not None and not (isinstance(item["step"], str) and _STEP_ID.match(item["step"])):
            return f"{label}: see_also.step is the id of a step of that setup"
        text = item.get("text")
        if text is not None and not (isinstance(text, str) and text.strip() and len(text) <= MAX_SEE_ALSO_TEXT):
            return f"{label}: see_also.text is a line under the link (at most {MAX_SEE_ALSO_TEXT} characters)"
        if problem := _check_carry(item.get("carry"), keys, f"{label}: see_also"):
            return problem
    return None


def _check_carry(carry: Any, keys: tuple[set[str], set[str]], what: str) -> str | None:
    """``carry`` of a link to another setup (``see_also``, ``empty_next``, ``next``): {its key: "key" | "key.field"}, a choice made here
    or a field of an entry chosen here, handed on so the other setup opens with it chosen."""
    if carry is None:
        return None
    if not isinstance(carry, dict) or not carry:
        return f"{what}.carry is {{its key: this setup's key, or key.field}}"
    known, entries = keys
    for to, from_ in carry.items():
        if not (isinstance(to, str) and NAME.match(to)) or to in RESERVED_KEYS:
            return f"{what}.carry key {to!r} is not a choice name (lowercase, not one of {', '.join(RESERVED_KEYS)})"
        key, _, field = from_.partition(".") if isinstance(from_, str) else ("", "", "")
        if field and not (key in entries and _is_field(field)):
            return f"{what}.carry {from_!r} is key.field, a field of an entry a choose step here (or before) picks"
        if not field and key not in known:
            return f"{what}.carry {from_!r} names no choice made here or before"
    return None


SETUP_LINK_KEYS = frozenset({"text", "setup", "step", "carry"})


def _check_setup_link(link: dict, keys: tuple[set[str], set[str]], what: str, max_text: int) -> str | None:
    """A link that opens another setup, as ``see_also`` does, in ``empty_next`` or a ``next`` line: ``{text, setup, step?, carry?}``.
    The page carries the choices and the way back here (``back``), so the other setup says where the person came from."""
    if unknown := sorted(set(link) - SETUP_LINK_KEYS):
        return f"{what} has unknown keys {', '.join(unknown)}; a link to another setup has text, setup, step and carry"
    text = link.get("text")
    if not (isinstance(text, str) and text.strip() and len(text) <= max_text):
        return f"{what}.text is the link's words (at most {max_text} characters)"
    if not (isinstance(link.get("setup"), str) and SLUG.match(link["setup"])):
        return f"{what}.setup is the slug of a guided setup (lowercase letters, digits, - or _)"
    if link.get("step") is not None and not (isinstance(link["step"], str) and _STEP_ID.match(link["step"])):
        return f"{what}.step is the id of a step of that setup"
    return _check_carry(link.get("carry"), keys, what)


def _check_empty(step: dict, earlier: set[str], label: str, keys: tuple[set[str], set[str]] = (set(), set())) -> str | None:
    """What a step says when it has nothing to show, the same on every kind (a pick, a list, a gallery, a run): ``empty`` is the line,
    in the package's words (the page has a plain default that says why), and ``empty_next`` where it points from there: ``{step}``, an
    earlier step of the setup (the one that makes what is missing), ``{text, setup, step?, carry?}``, a step of another setup opened
    with the choices it carries and the way back (as ``see_also``), or ``{text, href}``, a path in the app; a ``{step}`` may carry
    ``text`` too, to say it otherwise than *Go to "…"*."""
    empty = step.get("empty")
    if empty is not None and not (isinstance(empty, str) and empty.strip() and len(empty) <= MAX_EMPTY):
        return f"{label}: empty is the line shown when the step has nothing to show or do (at most {MAX_EMPTY} characters)"
    go = step.get("empty_next")
    if go is None:
        return None
    if isinstance(go, dict) and go.get("setup") is not None:
        return _check_setup_link(go, keys, f"{label}: empty_next", MAX_EMPTY_NEXT)
    if not isinstance(go, dict) or (go.get("step") is None) == (go.get("href") is None):
        return f"{label}: empty_next is where an empty step points: {{step}}, an earlier step, or {{text, href}}, a path in the app"
    text, href = go.get("text"), go.get("href")
    if (text is not None or href is not None) and not (isinstance(text, str) and text.strip() and len(text) <= MAX_EMPTY_NEXT):
        return f"{label}: empty_next.text is the link's words (at most {MAX_EMPTY_NEXT} characters), needed with an href"
    if href is not None and (not isinstance(href, str) or not href.startswith("/") or href.startswith("//")):
        return f"{label}: empty_next.href is a path in the app, starting with /"
    if href is None and (not isinstance(go["step"], str) or go["step"] not in earlier):
        return f"{label}: empty_next names step {go['step']!r}, which is not before it"
    return None


def _check_selection(key: Any, lists: set[str], label: str) -> str | None:
    """``selection`` on any step: the picks of an earlier multi-select step, shown as cards above it ("these 12 pictures")."""
    if key is None or key in lists:
        return None
    return f"{label}: selection names {key!r}, which no earlier multi-select step (choose with multiple: true) sets"


def _check_next(lines: Any, slug: str, keys: tuple[set[str], set[str]] = (set(), set())) -> str | None:
    """``next``: what to do once the wizard is done, each ``{text, href?}`` (an href is a path inside the app, never a full address), or
    ``{text, setup, step?, carry?}``: another setup, opened with the choices it carries and the way back to this one's end."""
    if lines is None:
        return None
    if not isinstance(lines, list) or len(lines) > MAX_NEXT:
        return f"wizard {slug!r}: next is a list of at most {MAX_NEXT} {{text, href?}} lines"
    for line in lines:
        if not isinstance(line, dict) or not isinstance(line.get("text"), str) or not line["text"].strip():
            return f"wizard {slug!r}: each next line needs text"
        if line.get("setup") is not None:
            if problem := _check_setup_link(line, keys, f"wizard {slug!r}: a next line", MAX_NEXT_TEXT):
                return problem
            continue
        href = line.get("href")
        if href is not None and (not isinstance(href, str) or not href.startswith("/") or href.startswith("//")):
            return f"wizard {slug!r}: a next line's href is a path in the app, starting with /"
    return None


def _check_when(when: Any, known: set[str], label: str) -> str | None:
    if when is None:
        return None
    if not isinstance(when, dict) or when.get("op") not in WHEN_OPS:
        return f"{label}: when must be {{ctx, op}} with op one of {', '.join(WHEN_OPS)}"
    if not isinstance(when.get("ctx"), str) or when["ctx"] not in known:
        return f"{label}: when names {when.get('ctx')!r}, which no earlier step sets"
    if when["op"] in ("eq", "neq") and not isinstance(when.get("value"), str):
        return f"{label}: when {when['op']} needs a text value"
    return None


class _Step:
    """One step being checked: its label for messages, and the context keys the steps before it set."""

    def __init__(self, step: dict, known: set[str], entries: set[str], label: str, step_ids: set[str] | None = None, lists: set[str] | None = None):
        self.step, self.known, self.entries, self.label = step, known, entries, label
        self.step_ids = step_ids or set()  # the ids of the steps before this one
        self.lists = lists or set()  # the keys earlier multi-select steps set

    def ctx(self, key: str) -> str | None:
        """`key` of this step names the entry an earlier `choose` step picked."""
        value = self.step.get(key)
        if not isinstance(value, str):
            return f"{self.label}: {key} must name a context key"
        if value in self.entries:
            return None
        if value in self.lists:
            return f"{self.label}: {key} names {value!r}, a multi-select step's list of picks, not one entry"
        if value in self.known:
            return f"{self.label}: {key} names {value!r}, which is an option, not an entry an earlier step chose"
        return f"{self.label}: {key} names {value!r}, which no earlier step sets"

    def refs_known(self, value: Any, what: str) -> str | None:
        bad = next((r for r in _refs(value) if r not in self.known), None)
        return None if bad is None else f"{self.label}: {what} uses ${{{bad}}}, which no earlier step sets"

    def refs_one(self, value: Any, what: str) -> str | None:
        """Like refs_known, for a value that goes into ONE field (a scope, a new entry's data): a multi-select's list cannot."""
        if problem := self.refs_known(value, what):
            return problem
        bad = next((r for r in _refs(value) if r in self.lists), None)
        return None if bad is None else f"{self.label}: {what} uses ${{{bad}}}, a list of picks: a field holds one value (use it in a run's inputs)"

    def entry_type(self) -> str | None:
        found = self.step.get("entry_type")
        return None if isinstance(found, str) and SLUG.match(found) else f"{self.label} needs an entry_type slug"

    def sets_context(self) -> str | None:
        key = self.step.get("as")
        if not isinstance(key, str) or not NAME.match(key):
            return f"{self.label} needs `as`, the context key it sets"
        if key in RESERVED_KEYS:
            return f"{self.label}: `as` cannot be {key!r}, the page uses that name itself"
        if key in self.known:
            return f"{self.label}: `as` {key!r} is already set by an earlier step"
        return None


def _check_option(s: _Step) -> str | None:
    of, options = s.step.get("templates"), s.step.get("options")
    if of is not None:
        # The choices are an entry type's templates, read when the step is drawn: the package lists none.
        if options is not None:
            return f"{s.label}: give options or templates, not both (templates: the choices are an entry type's templates)"
        if not (isinstance(of, str) and SLUG.match(of)):
            return f"{s.label}: templates is the slug of the entry type whose templates are the choices, e.g. artwork"
    else:
        valid = isinstance(options, list) and all(
            isinstance(o, dict) and isinstance(o.get("value"), str) and o["value"] and isinstance(o.get("label"), str) for o in options
        )
        if not valid or len(options) < 2:
            return f"{s.label} needs at least two options, each with a value and a label"
        if len({o["value"] for o in options}) != len(options):
            return f"{s.label} has two options with the same value"
    if s.step.get("optional") is not None and not isinstance(s.step["optional"], bool):
        return f"{s.label}: optional is true or false (true lets the person skip the question, and what depends on an answer stays hidden)"
    return s.sets_context()


_TEMPLATE_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


def _check_upload_spec(s: _Step, upload: Any, what: str) -> str | None:
    """`upload` of a gallery or of a choose step's `create`: {field, accept?}, the asset field a file goes into and the file input's accept."""
    if not (isinstance(upload, dict) and _is_field(upload.get("field"))):
        return f"{s.label}: {what} needs the asset field the file goes into"
    if upload.get("accept") is not None and not (isinstance(upload["accept"], str) and _ACCEPT.match(upload["accept"])):
        return f"{s.label}: {what}.accept is a file input's accept, like audio/* or image/png,.webp"
    if upload.get("assets") is not None and not isinstance(upload["assets"], bool):
        return f"{s.label}: {what}.assets is true or false: whether the person may also choose a file already in the workspace's assets"
    if upload.get("template") is not None and not (isinstance(upload["template"], str) and _TEMPLATE_SLUG.match(upload["template"])):
        return f"{s.label}: {what}.template is the slug of one of the entry type's templates, e.g. ornament"
    if upload.get("seconds") is not None and not _is_field(upload["seconds"]):
        return f"{s.label}: {what}.seconds is the number field that takes the sound's length, measured in the browser"
    if (script := upload.get("script")) is not None and not (
        isinstance(script, list) and 1 <= len(script) <= MAX_SCRIPT and all(_is_field(k) for k in script) and len(set(script)) == len(script)
    ):
        return f"{s.label}: {what}.script is 1 to {MAX_SCRIPT} different field keys of the form, whose text the recorder shows large to read from"
    # What a gallery add form's own file box says (a take's wording is the default).
    for word, longest in (("label", 60), ("help", 300), ("hint", 100)):
        if upload.get(word) is not None and not (isinstance(upload[word], str) and upload[word].strip() and len(upload[word]) <= longest):
            return f"{s.label}: {what}.{word} is a short text of at most {longest} characters"
    return None


def _check_create(s: _Step, create: Any, word: str = "create") -> str | None:
    """The form that makes a new entry: a choose step's ``create``, or a gallery's ``add`` (``word`` names it in messages)."""
    if not isinstance(create, dict):
        return f"{s.label}: {word} must be an object like {{fields: [...], data: {{...}}}}"
    if create.get("fields") is not None and (problem := _keys(create["fields"], f"{s.label}: {word}.fields")):
        return problem
    if create.get("data") is not None and not isinstance(create["data"], dict):
        return f"{s.label}: {word}.data must be an object"
    if create.get("upload") is not None and (problem := _check_upload_spec(s, create["upload"], f"{word}.upload")):
        return problem
    return s.refs_one(create.get("data"), f"{word}.data")


def _check_subtitle(s: _Step) -> str | None:
    """``subtitle``: the field shown under each title, or a list of up to three (a line's words, then its status), joined with a dot."""
    sub = s.step.get("subtitle")
    if sub is None or _is_field(sub):
        return None
    if isinstance(sub, list) and 1 <= len(sub) <= 3 and all(_is_field(k) for k in sub):
        return None
    return f"{s.label}: subtitle must be a field key, or a list of up to three of them"


MAX_MARKS = 2


def _check_marks(s: _Step) -> str | None:
    """``marks``: up to two ``{field, text}``; a choice whose ``field`` holds something (a file, a number, words) shows ``text`` as a small
    label beside its name: a line with a take shows "audio", so a pick says what is already there."""
    marks = s.step.get("marks")
    if marks is None:
        return None
    ok = (
        isinstance(marks, list)
        and 1 <= len(marks) <= MAX_MARKS
        and all(
            isinstance(m, dict) and _is_field(m.get("field")) and isinstance(m.get("text"), str) and 0 < len(m["text"].strip()) <= 24 for m in marks
        )
    )
    return None if ok else f"{s.label}: marks is a list of up to {MAX_MARKS} {{field, text}}, the text a few words"


def _check_multiple(s: _Step) -> str | None:
    """A multi-select choose: ``multiple`` true, cards of ``entry_type`` or of the workspace's ``assets`` (filters), and no ``create``."""
    step = s.step
    if step.get("multiple") is not True:
        if step.get("multiple") is not None and step["multiple"] is not False:
            return f"{s.label}: multiple is true or false (true: pick several, kept as a list)"
        return f"{s.label}: assets (cards of the workspace's files) needs multiple: true" if step.get("assets") is not None else None
    if step.get("create") is not None:
        return f"{s.label}: a multi-select step picks what there is; it cannot create (make them in a step before it)"
    assets = step.get("assets")
    if assets is None:
        return None
    if step.get("entry_type") is not None:
        return f"{s.label}: pick from entry_type or from assets, not both"
    if not isinstance(assets, dict) or any(k not in ASSET_FILTERS for k in assets):
        return f"{s.label}: assets is an object of the Assets library's filters: {', '.join(ASSET_FILTERS)}"
    for key, value in assets.items():
        if key in ("unattached", "unused") and not isinstance(value, bool):
            return f"{s.label}: assets.{key} is true or false"
        texts = isinstance(value, str) or (isinstance(value, list) and all(isinstance(v, str) for v in value))
        if key not in ("unattached", "unused") and not texts:
            return f"{s.label}: assets.{key} is text, or a list of texts"
    for key in ("scope", "picture", "subtitle", "sort"):
        if step.get(key) is not None:
            return f"{s.label}: {key} is for entries; a step over assets shows each file's own picture and name"
    return s.sets_context() or s.refs_one(assets, "assets")


def _check_only(s: _Step) -> str | None:
    """``only_with`` / ``only_without`` on a pick, a list or a gallery: ``{entry_type, field, scope?}`` keeps only the entries that an
    entry of ``entry_type`` points at (its ``field`` holds their slug: a beat that has lines), or only those none does. ``scope``
    ({field: "${key}"}, as a pick's) narrows the pointing entries to earlier choices. The entries query does it in one go
    (services/entries/query.py, referenced_by)."""
    for key in ("only_with", "only_without"):
        by = s.step.get(key)
        if by is None:
            continue
        if s.step.get("assets") is not None:
            return f"{s.label}: {key} is for entries; a step over assets lists files"
        kept = "the entries whose field holds the slug of the ones kept"
        if problem := _check_referenced_by(s, by, key, holds=kept, as_scope="a pick's scope") or s.refs_one(by.get("scope"), f"{key}.scope"):
            return problem
    return None


def _check_referenced_by(s: _Step, by: Any, what: str, *, holds: str, as_scope: str) -> str | None:
    """The shape of ``{entry_type, field, scope?}``: the entries of another type whose ``field`` points at a card."""
    if not (isinstance(by, dict) and isinstance(by.get("entry_type"), str) and SLUG.match(by["entry_type"]) and _is_field(by.get("field"))):
        return f"{s.label}: {what} is {{entry_type, field, scope?}}: {holds}"
    if extra := sorted(set(by) - {"entry_type", "field", "scope"}):
        return f"{s.label}: {what} takes entry_type, field and scope, not {', '.join(extra)}"
    scope = by.get("scope")
    if scope is not None and (not isinstance(scope, dict) or not all(_is_field(k) and isinstance(v, str) for k, v in scope.items())):
        return f"{s.label}: {what}.scope maps field keys to values, as {as_scope}"
    return None


def _check_choose(s: _Step) -> str | None:
    if problem := _check_multiple(s) or _check_only(s):
        return problem
    if s.step.get("assets") is not None:  # a multi-select over assets: _check_multiple checked it all
        return None
    if problem := _check_sort(s):
        return problem
    scope, create = s.step.get("scope"), s.step.get("create")
    if scope is not None and (not isinstance(scope, dict) or not all(_is_field(k) for k in scope)):
        return f"{s.label}: scope must map field keys to values"
    if s.step.get("picture") is not None and not _is_field(s.step["picture"]):  # a pick with a picture is drawn as tiles, not a plain list
        return f"{s.label}: picture must be a field key"
    if s.step.get("cards") is not None and not isinstance(s.step["cards"], bool):
        return f"{s.label}: cards is true or false: whether the choices are tiles even when the type has no picture (a letter stands for it)"
    if problem := _check_subtitle(s) or _check_marks(s):
        return problem
    return s.sets_context() or s.entry_type() or s.refs_one(scope, "scope") or (create is not None and _check_create(s, create)) or None


def _check_form(s: _Step) -> str | None:
    return s.ctx("entry") or _keys(s.step.get("fields"), f"{s.label}: fields")


def _check_upload(s: _Step) -> str | None:
    accept = s.step.get("accept", [])
    if s.step.get("mode") not in UPLOAD_MODES:
        return f"{s.label}: mode must be asset or text"
    if not _is_field(s.step.get("field")):
        return f"{s.label} needs the field key the file goes into"
    if not isinstance(accept, list) or not all(isinstance(a, str) and _EXT.match(a) for a in accept):
        return f"{s.label}: accept is a list of extensions like .fountain"
    if (script := s.step.get("script")) is not None and not (
        isinstance(script, list) and 1 <= len(script) <= MAX_SCRIPT and all(_is_field(k) for k in script) and len(set(script)) == len(script)
    ):
        return f"{s.label}: script is 1 to {MAX_SCRIPT} different field keys of the entry, whose text the recorder shows large to read from"
    return s.ctx("entry")


MAX_LIST_WHERE = 6  # conditions of a list's `where` / `or_where`
MAX_FLAGS = 6
# What only a list without a parent takes: the parent's list is all on one page with its Add row, as before.
SCOPED_LIST_KEYS = ("where", "or_where", "flags", "check", "facet", "fill", "picture", "subtitle")


def _check_conditions(s: _Step, conds: Any, what: str, *, refs: bool) -> str | None:
    """A list of plain conditions, as a collect's ``where``: ``{field, op, value?}`` on a field key (``publish_status``, the entry's own
    status, or ``metadata.<key>`` included), all of which must hold. With ``refs`` a value may read an earlier single choice (``${key}``)."""
    if not isinstance(conds, list) or not 1 <= len(conds) <= MAX_LIST_WHERE:
        return f"{s.label}: {what} is a list of 1 to {MAX_LIST_WHERE} conditions, each {{field, op, value?}}"
    for cond in conds:
        if not _is_condition_field(cond.get("field") if isinstance(cond, dict) else None):
            return f"{s.label}: {what}: each condition is {{field, op, value?}} on a field key"
        if cond.get("op", "eq") not in WHERE_OPS:
            return f"{s.label}: {what}: op is one of {', '.join(WHERE_OPS)}"
        if not refs and _refs(cond.get("value")):
            return f"{s.label}: {what} uses no ${{…}}: it is counted over the entries the list shows"
    return s.refs_one(conds, what) if refs else None


def _check_scoped_list(s: _Step) -> str | None:
    """A list with no parent: the entries of ``entry_type`` that meet ``where`` (or ``or_where``), a page at a time, with a search, the
    ``columns`` editable on each card. ``flags`` ({label, where, attention?}) mark the cards that meet them and filter by them; ``check``
    ({field, label}) is a yes/no field drawn as a button on each card ("Looks right") and counted; ``facet`` a select field whose values
    filter the cards (a page of a site); ``fill`` the columns a box can fill on every card of the page where they are empty. It edits what
    it lists and makes nothing: no ``add``, no ``create_data``."""
    step = s.step
    if step.get("add") not in (None, False) or step.get("create_data") is not None:
        return f"{s.label}: a list without a parent edits what it lists; it adds nothing (no add, no create_data)"
    for key in ("where", "or_where"):
        if step.get(key) is not None and (problem := _check_conditions(s, step[key], key, refs=True)):
            return problem
    if step.get("or_where") is not None and step.get("where") is None:
        return f"{s.label}: or_where adds entries to those that meet where: give where too"
    if (flags := step.get("flags")) is not None:
        if not isinstance(flags, list) or not 1 <= len(flags) <= MAX_FLAGS:
            return f"{s.label}: flags is a list of 1 to {MAX_FLAGS} flags, each {{label, where, attention?}}"
        for flag in flags:
            if not isinstance(flag, dict) or not isinstance(flag.get("label"), str) or not flag["label"].strip() or len(flag["label"]) > 60:
                return f"{s.label}: each flag needs a label, a few words (at most 60 characters) like No price"
            if flag.get("attention") is not None and not isinstance(flag["attention"], bool):
                return f"{s.label}: a flag's attention is true or false (false: shown, but it does not need attention)"
            if problem := _check_conditions(s, flag.get("where"), f"flag {flag['label']!r}", refs=False):
                return problem
    if (check := step.get("check")) is not None and not (
        isinstance(check, dict) and _is_field(check.get("field")) and isinstance(check.get("label"), str) and 0 < len(check["label"].strip()) <= 40
    ):
        return f"{s.label}: check is {{field, label}}: a yes/no field, and the words on its button (at most 40 characters)"
    if step.get("facet") is not None and not _is_field(step["facet"]):
        return f"{s.label}: facet must be a field key (a select field whose values filter the cards)"
    if (fill := step.get("fill")) is not None:
        if problem := _keys(fill, f"{s.label}: fill"):
            return problem
        if strays := [k for k in fill if k not in step["columns"]]:
            return f"{s.label}: fill names {', '.join(strays)}, which columns does not have"
    if step.get("picture") is not None and not _is_field(step["picture"]):
        return f"{s.label}: picture must be a field key"
    return _check_subtitle(s)


ENTRY_SORTS = ("title", "created_at", "updated_at")  # the entries query's own columns a step may order by, besides a field
THEN_SORTS = ("created_at", "updated_at")  # the columns that may break ties in a field: a line's takes in the order recorded


def sort_problem(sort: Any) -> str | None:
    """What is wrong with a named order, or None. ``natural`` (by title, 2 before 10, the default) or ``{by, direction?, then?}``,
    asked of the entries query: ``created_at`` (the order they were made: a script's scenes as they first appear) or a field key,
    numbers as numbers (a beat's number, a line's order); ``direction`` asc (the default) or desc; ``then``, with a field ``by``, a
    second field (a story's lines: by beat, then order) or ``created_at``/``updated_at`` for those alike in the first (a story's
    takes: by line, then as recorded). A guided step's ``sort`` and a related list's (``children`` of an entry type's schema) alike."""
    if sort in (None, "natural"):
        return None
    if isinstance(sort, dict) and not (set(sort) - {"by", "direction", "then"}) and sort.get("direction", "asc") in ("asc", "desc"):
        by, then = sort.get("by"), sort.get("then")
        if then is None and isinstance(by, str) and (by in ENTRY_SORTS or _is_field(by)):
            return None
        by_field = _is_field(by) and by not in ENTRY_SORTS
        if by_field and (then in THEN_SORTS or _is_field(then) and then not in ENTRY_SORTS):  # a story's lines: by beat, then order
            return None
    return (
        f"sort is natural (by title, 2 before 10), or {{by, direction?, then?}}: by {', '.join(ENTRY_SORTS)} or a field key "
        f"(numbers as numbers, text as people read it), direction asc or desc, then a second field key (or {' or '.join(THEN_SORTS)}) "
        "for those alike in the first"
    )


def _check_sort(s: _Step) -> str | None:
    """``sort`` on a pick, a list with a parent or a gallery (``sort_problem``)."""
    problem = sort_problem(s.step.get("sort"))
    return f"{s.label}: {problem}" if problem else None


def _check_list(s: _Step) -> str | None:
    if problem := _check_only(s):
        return problem
    parented = [k for k in ("parent", "parent_field") if s.step.get(k) is not None]
    if not parented:  # the entries of a type, narrowed by `where`, rather than those that belong to a parent
        return s.entry_type() or _keys(s.step.get("columns"), f"{s.label}: columns") or _check_scoped_list(s)
    if not _is_field(s.step.get("parent_field")):
        return f"{s.label} needs parent_field, the field that holds the parent's slug"
    if extra := [k for k in SCOPED_LIST_KEYS if s.step.get(k) is not None]:
        return f"{s.label}: {', '.join(extra)} is for a list without a parent; a parent's list is all on one page with its Add row"
    if problem := _check_sort(s):
        return problem
    return (
        s.entry_type()
        or s.ctx("parent")
        or _keys(s.step.get("columns"), f"{s.label}: columns")
        or s.refs_one(s.step.get("create_data"), "create_data")
    )


def _check_one_check(s: _Step, check: Any) -> str | None:
    if not isinstance(check, dict) or not isinstance(check.get("label"), str) or not isinstance(check.get("query"), dict):
        return f"{s.label}: each check needs a label and a query"
    value = check.get("value")
    if check.get("op") not in CHECK_OPS or not isinstance(value, int) or isinstance(value, bool):
        return f"{s.label}: each check compares with one of {', '.join(CHECK_OPS)} to a whole number"
    if not isinstance(check["query"].get("entry_type"), str):
        return f"{s.label}: each check's query needs an entry_type"
    if check.get("step") is not None and check["step"] not in s.step_ids:
        return f"{s.label}: check {check['label']!r} names step {check['step']!r}, which is not before it"
    return s.refs_known(check["query"], "a check")


def _check_run(s: _Step, *, listed: bool = True) -> str | None:
    """A run step, or a gallery's generate (``listed`` False: it lists nothing, so its button cannot count)."""
    inputs = s.step.get("inputs", {})
    if not isinstance(s.step.get("workflow"), str) or not SLUG.match(s.step["workflow"]):
        return f"{s.label} needs the slug of the workflow it runs"
    if not isinstance(inputs, dict) or not all(NAME.match(str(k)) and isinstance(v, str) for k, v in inputs.items()):
        return f"{s.label}: inputs must map the workflow's input names to text"
    if s.step.get("button") is not None and not isinstance(s.step["button"], str):
        return f"{s.label}: button must be text"
    if any(ref != "count" or not listed for ref in _refs(s.step.get("button"))):
        if listed:
            return f"{s.label}: button may only use ${{count}}, how many it lists"
        return f"{s.label}: button is plain text (no ${{count}}: it lists nothing)"
    redo = s.step.get("redo")
    if redo is not None and not (listed and isinstance(redo, str) and redo.strip() and len(redo) <= MAX_CHOICE_LABEL):
        return f"{s.label}: redo is the label of the workflow's own choice (Redo) that runs the step again, at most {MAX_CHOICE_LABEL} characters"
    requires = s.step.get("requires")
    if requires is not None:
        if not isinstance(requires, dict) or not _is_field(requires.get("field")):
            return f"{s.label}: requires must be {{entry, field}}, the field that has to hold something before it can run"
        if (problem := _Step(requires, s.known, s.entries, s.label, lists=s.lists).ctx("entry")) is not None:
            return problem
    return s.refs_known(inputs, "inputs") or _check_paid(s, s.step.get("paid"), "paid", chosen=True) or (_check_run_list(s) if listed else None)


MAX_CHOICE_LABEL = 40  # a run step's `redo`: an approval choice's label, as the workflow writes it
MAX_LEFT_OUT = 4
MAX_RUN_BADGES = 2
MAX_PAID_FIELDS = 6
PAID_KEYS = ("service", "cost", "entry", "sends", "needs")


def _check_paid(s: _Step, spec: Any, what: str, *, chosen: bool, form: list | None = None) -> str | None:
    """``paid``: the action sends something to an outside service that charges for it (a voice from ElevenLabs, a picture from an image
    model), so the page says so before anything goes, in a marked notice, and keeps the button in a section of its own. ``true``, or
    ``{service?, cost?, sends?, needs?}``: ``service`` names it, ``cost`` says what it costs in the package's words, ``sends`` (up to 6
    field keys) is the text that goes, shown as it is now, and ``needs`` (some of ``sends``) the fields that should not be empty: the page
    warns when one is. Whose fields they are depends on where ``paid`` is: a run step or a generate (``chosen``) names the chosen entry
    in ``entry``; a card action sends its card's; an add button its form's (``form``: the add form's fields)."""
    if spec is None or isinstance(spec, bool):
        return None
    if not isinstance(spec, dict) or any(k not in PAID_KEYS for k in spec):
        return f"{s.label}: {what} is true, or {{service?, cost?, sends?, needs?}}: the service it pays, and the fields it sends"
    for key, most in (("service", 40), ("cost", 120)):
        if spec.get(key) is not None and not (isinstance(spec[key], str) and spec[key].strip() and len(spec[key]) <= most):
            return f"{s.label}: {what}.{key} is a few words (at most {most} characters)"
    sends, needs = spec.get("sends"), spec.get("needs")
    if sends is not None and ((problem := _keys(sends, f"{s.label}: {what}.sends")) or len(sends) > MAX_PAID_FIELDS):
        return problem or f"{s.label}: {what}.sends is at most {MAX_PAID_FIELDS} field keys"
    if needs is not None and (not isinstance(needs, list) or not needs or any(k not in (sends or []) for k in needs)):
        return f"{s.label}: {what}.needs lists the fields of sends that should not be empty"
    if not chosen:
        if spec.get("entry") is not None:
            return f"{s.label}: {what}.entry is for a run: here the fields sent are the card's own, or the form's"
        if form is not None and (strangers := [k for k in sends or [] if k not in form]):
            return f"{s.label}: {what}.sends names {', '.join(strangers)}, which the form does not have (add.fields)"
        return None
    if (spec.get("entry") is None) != (sends is None):
        return f"{s.label}: {what}.entry and {what}.sends go together: the chosen entry, and its fields that are sent"
    return None if sends is None else _Step(spec, s.known, s.entries, f"{s.label}: {what}", lists=s.lists).ctx("entry")


def _check_run_list(s: _Step) -> str | None:
    """What a run step shows besides its button. The entries the workflow will act on are listed from the workflow itself (its first
    step, a collect: services/automation/selection.py); the step only says how a row looks (``audio``, ``badges`` (up to 2), ``subtitle``,
    as a gallery's), what to say when there is none (``empty``, as any step's: ``_check_empty``) and, in ``left_out``
    (up to 4 ``{label, where}``), the package's words for what is not in the list: each ``where`` (a collect's ``where``, 1 to 4 plain
    conditions) is counted over the rest of the collect's query, "Not included: 1 music". ``report`` ({entry, field, label?}) is a field
    of a chosen entry the run writes, shown on the step with a link to edit it: what a check found."""
    step = s.step
    if step.get("audio") is not None and not _is_field(step["audio"]):
        return f"{s.label}: audio must be a field key"
    if (badges := step.get("badges")) is not None and ((problem := _keys(badges, f"{s.label}: badges")) or len(badges) > MAX_RUN_BADGES):
        return problem or f"{s.label}: badges is at most {MAX_RUN_BADGES} field keys"
    if problem := _check_subtitle(s):
        return problem
    if (left := step.get("left_out")) is not None:
        if not isinstance(left, list) or not 1 <= len(left) <= MAX_LEFT_OUT:
            return f"{s.label}: left_out is a list of 1 to {MAX_LEFT_OUT} reasons, each {{label, where}}"
        for reason in left:
            if problem := _check_reason(s, reason):
                return problem
    if (report := step.get("report")) is not None:
        if not isinstance(report, dict) or not _is_field(report.get("field")):
            return f"{s.label}: report is {{entry, field, label?}}, the field of a chosen entry the run writes"
        if problem := _Step(report, s.known, s.entries, f"{s.label}: report", lists=s.lists).ctx("entry"):
            return problem
        if report.get("label") is not None and not (isinstance(report["label"], str) and report["label"].strip() and len(report["label"]) <= 60):
            return f"{s.label}: report.label is a short heading (at most 60 characters)"
    return None


def _check_reason(s: _Step, reason: Any) -> str | None:
    if not isinstance(reason, dict) or not isinstance(reason.get("label"), str) or not reason["label"].strip() or len(reason["label"]) > 60:
        return f"{s.label}: each left_out reason needs a label, a few words (at most 60 characters) like music"
    where = reason.get("where")
    if not isinstance(where, list) or not 1 <= len(where) <= 4:
        return f"{s.label}: left_out {reason['label']!r}: where is 1 to 4 conditions, as a collect's"
    for cond in where:
        if not _is_condition_field(cond.get("field") if isinstance(cond, dict) else None):
            return f"{s.label}: left_out {reason['label']!r}: each condition is {{field, op, value?}} on a field key"
        if cond.get("op") not in WHERE_OPS:
            return f"{s.label}: left_out {reason['label']!r}: op is one of {', '.join(WHERE_OPS)}"
        if _refs(cond.get("value")):
            return f"{s.label}: left_out {reason['label']!r} uses no ${{…}}: it is counted over the workflow's own query, already narrowed"
    return None


def _check_add_extras(s: _Step, add: Any) -> str | None:
    """What a gallery's ``add`` form may carry beyond fields and data: ``open`` (shown open), ``title``, ``prefill`` ({field: "key.field"}: start
    from the chosen entry's own value, a take from its line's words), ``file`` (a Record/Upload box in the form, as ``upload``;
    its ``label``, ``help`` and ``hint`` say what the file is, a take by default; its ``script`` names up to three of the form's fields
    whose current text the recorder shows large, above its controls, to read from: a take's words and direction) and ``buttons``
    (up to 3 ways to save, each ``{label, data?, file?}``: its data is added to the entry, ``file`` is "required" or "none")."""
    if not isinstance(add, dict):
        return None
    if add.get("open") is not None and not isinstance(add["open"], bool):
        return f"{s.label}: add.open is true or false"
    if add.get("title") is not None and not (isinstance(add["title"], str) and add["title"].strip() and len(add["title"]) <= 60):
        return f"{s.label}: add.title is a short heading for the form"
    if (prefill := add.get("prefill")) is not None:
        if not isinstance(prefill, dict) or len(prefill) > MAX_PREFILL or not all(_is_field(k) for k in prefill):
            return f'{s.label}: add.prefill maps up to {MAX_PREFILL} field keys to "key.field", an entry an earlier step chose and one of its fields'
        for value in prefill.values():
            for source in str(value).split("|"):  # "a.x|a.y": the first of them that has a value
                key, _, field = source.partition(".")
                if key not in s.entries or not _is_field(field):
                    return (
                        f"{s.label}: add.prefill {value!r} must be keys an earlier choose step set, each a dot and a field key (several joined by |)"
                    )
    if add.get("file") is not None and (problem := _check_upload_spec(s, add["file"], "add.file")):
        return problem
    if isinstance(add.get("file"), dict) and add["file"].get("script") is not None:
        shown = [f for f in add["file"]["script"] if f not in (add.get("fields") or [])]
        if shown:
            return f"{s.label}: add.file.script names {', '.join(shown)}, which the form does not have (add.fields)"
    if (buttons := add.get("buttons")) is not None:
        if not isinstance(buttons, list) or not 1 <= len(buttons) <= 3:
            return f"{s.label}: add.buttons is a list of 1 to 3 buttons"
        for b in buttons:
            if not isinstance(b, dict) or not isinstance(b.get("label"), str) or not b["label"].strip():
                return f"{s.label}: each add button needs a label"
            data = b.get("data")
            if data is not None and not (
                isinstance(data, dict) and all(_is_field(k) and isinstance(v, str | int | float | bool) for k, v in data.items())
            ):
                return f"{s.label}: a button's data maps field keys to text, numbers or true/false"
            if b.get("file") not in (None, "required", "none"):
                return f"{s.label}: a button's file is required or none"
            if b.get("skip_required") is not None and not isinstance(b["skip_required"], bool):
                return f"{s.label}: a button's skip_required is true or false: whether the form's required fields stop it"
            if problem := _check_paid(s, b.get("paid"), "a button's paid", chosen=False, form=add.get("fields") or []):
                return problem
    return None


def _check_highlight(s: _Step, hi: Any) -> str | None:
    """A gallery's ``highlight``: ``{field, value, label}`` marks the card whose own field has that value (the take in use), or
    ``{referenced_by: {entry_type, field, scope?}, label, label_field?}`` marks a card that an entry of another type points at: its
    ``field`` holds the card's slug, and ``scope`` ({field: "${key}"}, as a choose step's) narrows those entries to earlier choices (an
    actor cast in this story: a cast member of the story whose ``actor`` is the actor). ``label_field``, a field of those entries,
    follows the label ("Cast as" + "Granny"). A scope value that is empty marks nothing."""
    if not isinstance(hi, dict) or not isinstance(hi.get("label"), str) or not hi["label"].strip():
        return f"{s.label}: highlight needs a label, the mark on the card"
    by = hi.get("referenced_by")
    if by is None:
        if _is_field(hi.get("field")) and isinstance(hi.get("value"), str) and hi.get("label_field") is None:
            return None
        return f"{s.label}: highlight is {{field, value, label}}, the card whose field has that value is marked with the label"
    if hi.get("field") is not None or hi.get("value") is not None:
        return f"{s.label}: highlight marks by its own field (field, value) or by referenced_by, not both"
    holds = "the entries whose field holds the card's slug"
    if problem := _check_referenced_by(s, by, "highlight.referenced_by", holds=holds, as_scope="a choose step's scope"):
        return problem
    if hi.get("label_field") is not None and not _is_field(hi["label_field"]):
        return f"{s.label}: highlight.label_field is a field of the referencing entries, whose value follows the label"
    return s.refs_one(by.get("scope"), "highlight.referenced_by.scope")


def _check_gallery_extras(s: _Step) -> str | None:
    """A gallery's presentation and card options: sort, card_actions, trash, layout, name, highlight, added, working."""
    step = s.step
    if problem := _check_sort(s):
        return problem
    if (acts := step.get("card_actions")) is not None:
        if not isinstance(acts, list) or not 1 <= len(acts) <= 4:
            return f"{s.label}: card_actions is a list of 1 to 4 buttons shown on each card"
        for a in acts:
            if not isinstance(a, dict) or not isinstance(a.get("label"), str) or not a["label"].strip():
                return f"{s.label}: each card action needs a label"
            setting = a.get("set")
            if not (
                isinstance(setting, dict) and setting and all(_is_field(k) and isinstance(v, str | int | float | bool) for k, v in setting.items())
            ):
                return f"{s.label}: a card action's set maps field keys to text, numbers or true/false"
            if a.get("file") is not None and (problem := _check_upload_spec(s, a["file"], "a card action's file")):
                return problem
            if a.get("file") is not None and a.get("paid"):
                return f"{s.label}: a card action that takes a file is not paid: it sends nothing out"
            if problem := _check_paid(s, a.get("paid"), "a card action's paid", chosen=False):
                return problem
            when = a.get("when")
            if when is not None and not (
                isinstance(when, dict) and _is_field(when.get("field")) and when.get("op") in ("eq", "neq") and isinstance(when.get("value"), str)
            ):
                return f"{s.label}: a card action's when is {{field, op: eq or neq, value}}: it shows only on cards that match"
    if step.get("trash") is not None and not isinstance(step["trash"], bool):
        return f"{s.label}: trash is true or false: each card gets a Move to Trash button"
    if step.get("layout") not in (None, "cards", "list"):
        return f"{s.label}: layout is cards (the default) or list"
    if (name := step.get("name")) is not None:
        if not isinstance(name, dict) or name.get("from") not in s.entries or not isinstance(name.get("noun"), str) or not name["noun"].strip():
            return f"{s.label}: name is {{from, noun}}: from is a key an earlier choose step set, noun the word that follows its title (take)"
        if name.get("placeholder") is not None and not (
            isinstance(name["placeholder"], str) and name["placeholder"].strip() and len(name["placeholder"]) <= 80
        ):
            return f"{s.label}: name.placeholder is the short hint shown in the name box (at most 80 characters)"
    if (hi := step.get("highlight")) is not None and (problem := _check_highlight(s, hi)):
        return problem
    if step.get("added") is not None and not (isinstance(step["added"], str) and step["added"].strip()):
        return f"{s.label}: added is the line shown after one is added or uploaded"
    return _check_working(s, step.get("working"))


def _check_working(s: _Step, working) -> str | None:
    """A gallery's `working`: the card status values that mean something is being made for it, each with the line the card shows meanwhile."""
    if working is None:
        return None
    if not (
        isinstance(working, dict)
        and 1 <= len(working) <= MAX_WORKING
        and all(isinstance(k, str) and SLUG.match(k) and isinstance(v, str) and v.strip() and len(v) <= MAX_WORKING_LINE for k, v in working.items())
    ):
        return (
            f"{s.label}: working maps up to {MAX_WORKING} status values (queued, redo) to the line a card shows while it is being made "
            f"(at most {MAX_WORKING_LINE} characters)"
        )
    return None


def _check_gallery(s: _Step) -> str | None:
    step = s.step
    scoped = [k for k in ("parent", "parent_field") if step.get(k) is not None]
    if len(scoped) == 1:
        return f"{s.label}: parent and parent_field go together (or neither)"
    if scoped and not _is_field(step.get("parent_field")):
        return f"{s.label}: parent_field must be a field key"
    for key in ("picture", "audio"):
        if step.get(key) is not None and not _is_field(step[key]):
            return f"{s.label}: {key} must be a field key"
    if problem := _check_subtitle(s):
        return problem
    if step.get("badges") is not None and (problem := _keys(step["badges"], f"{s.label}: badges")):
        return problem
    if problem := _check_gallery_extras(s) or _check_only(s):
        return problem
    if step.get("where") is not None and (problem := _check_conditions(s, step["where"], "where", refs=True)):
        return problem
    if step.get("add") is not None and (problem := _check_create(s, step["add"], "add") or _check_add_extras(s, step["add"])):
        return problem
    if (approve := step.get("approve")) is not None and not (
        isinstance(approve, list) and 1 <= len(approve) <= MAX_APPROVE and all(isinstance(w, str) and SLUG.match(w) for w in approve)
    ):
        return f"{s.label}: approve is a list of up to {MAX_APPROVE} workflow slugs whose approvals are shown on this step"
    if (upload := step.get("upload")) is not None and (problem := _check_upload_spec(s, upload, "upload")):
        return problem
    if (gen := step.get("generate")) is not None:
        if not isinstance(gen, dict):
            return f"{s.label}: generate must be an object like a run step"
        prompt = gen.get("prompt")
        if prompt is not None and not (isinstance(prompt, dict) and NAME.match(str(prompt.get("name"))) and isinstance(prompt.get("label"), str)):
            return f"{s.label}: generate.prompt needs a name and a label"
        typed = {prompt["name"]} if isinstance(prompt, dict) else set()
        if problem := _check_run(_Step(gen, s.known | typed, s.entries, f"{s.label} generate", lists=s.lists), listed=False):
            return problem
    return s.entry_type() or (s.ctx("parent") if scoped else None)


def _check_review(s: _Step) -> str | None:
    checks = s.step.get("checks")
    if not isinstance(checks, list) or not checks:
        return f"{s.label} needs checks"
    return next((problem for check in checks if (problem := _check_one_check(s, check))), None)


_CHECKS = {
    "option": _check_option,
    "choose": _check_choose,
    "form": _check_form,
    "upload": _check_upload,
    "list": _check_list,
    "gallery": _check_gallery,
    "run": _check_run,
    "review": _check_review,
}


def _check_step(
    step: dict, kind: str, known: set[str], entries: set[str], label: str, seen: set[str] | None = None, lists: set[str] | None = None
) -> str | None:
    return _CHECKS[kind](_Step(step, known, entries, label, seen, lists))
