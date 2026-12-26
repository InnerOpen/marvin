"""Blueprint schemas — declarative descriptions of workspace structure.

A *blueprint* says "here is a collection / entry type / scheduled task / workflow a workspace could
have" (or "these fields on an entry type", or "an incoming webhook"),
without creating anything. Core ships a catalog of them; integration providers contribute their own
(a provider may only ever *declare* — the SDK forbids it touching the database). One schema, three
consumers: the catalog a user browses, what an integration brings on install, and what the agent
offers to create.

Applying a blueprint is an upsert by slug that **creates what is missing and never overwrites what
exists** — a workspace may have customised its copy, and a blueprint is a starting point, not a
template the workspace is held to.
"""

import json
from typing import Annotated, Literal

from pydantic import UUID4, Field, PrivateAttr, StringConstraints, field_validator, model_validator

from marvin.schemas._marvin import _MarvinModel

BlueprintKind = Literal[
    "collection",
    "entry_type",
    "entry_fields",
    "scheduled_task",
    "event_subscription",
    "incoming_webhook",
    "workflow",
    "playbook",
    "wizard",
    "view",
    "record_type",
]

#: Kinds that wire up one *connection* rather than workspace content: they reference an integration
#: instance, so applying one needs to know which. The integration's own card supplies it.
PER_INTEGRATION_KINDS = ("event_subscription",)

#: Kinds that *do* something once switched on — send, fire, open an endpoint. They are always created
#: disabled: applying a blueprint gives you the wiring, turning it on stays a deliberate second act.
ACTS_WHEN_ENABLED_KINDS = ("scheduled_task", "event_subscription", "incoming_webhook", "workflow")

#: Payload keys a blueprint may never carry, by kind: an incoming webhook's token is its credential,
#: so it is only ever minted by an admin, never shipped in a declaration.
FORBIDDEN_PAYLOAD_KEYS = {"incoming_webhook": ("token",)}

#: What a parameter asks for. `entry_type`/`collection`/`integration` render as a picker fed by the
#: workspace's own content (for `integration`: its connections of the declaring provider) and are
#: validated against it — that is how a blueprint stays general without ever naming someone's content
#: model or connection.
ParameterKind = Literal["entry_type", "collection", "integration", "text", "number"]

#: `requires` entries look like "entry_type:<slug>" — a blueprint that references content the
#: workspace does not have is surfaced as unavailable rather than applied into a broken state.
REQUIREMENT_KINDS = ("entry_type", "collection")

CORE_SOURCE = "core"


#: The submission settings an `entry_fields` blueprint may set on a form (payload.submission): where its submissions go and what a
#: submission is. Deliberately these two and no others (honeypot, captcha, rate limits, redirects… stay the workspace's).
SUBMISSION_HOOK_VALUES = {"destination": ("audience", "entries"), "kind": ("message", "signup")}


#: What an `entry_fields` blueprint may say about a field the type already has (payload.relax): its `key`, and the two ways to loosen it.
#: Nothing else about the field can change (its type, label, options, group and the rest stay as the workspace has them).
RELAX_KEYS = ("key", "required", "helpText")


def _check_relax(relax, adds: set[str]) -> None:
    """payload.relax: a list of `{key, required: false?, helpText?}`, each loosening one existing field. Refuses what would tighten a field or
    change it in any other way, and says which field and why (a package author reads this)."""
    if not isinstance(relax, list) or not relax:
        raise ValueError("payload.relax must be a non-empty list of {key, required: false, helpText} edits")
    seen: set[str] = set()
    for edit in relax:
        key = edit.get("key") if isinstance(edit, dict) else None
        if not isinstance(key, str) or not key.strip():
            raise ValueError("each payload.relax edit needs the key of the field it loosens")
        if extra := [k for k in edit if k not in RELAX_KEYS]:
            raise ValueError(
                f"payload.relax can only loosen a field: for '{key}' it may set required (to false) and helpText, not {', '.join(map(str, extra))}"
            )
        if "required" in edit and edit["required"] is not False:
            raise ValueError(f"payload.relax can only make a field optional: '{key}' has required: {json.dumps(edit['required'])}, it must be false")
        if "helpText" in edit and not isinstance(edit["helpText"], str):
            raise ValueError(f"payload.relax helpText must be text (field '{key}')")
        if "required" not in edit and "helpText" not in edit:
            raise ValueError(f"payload.relax changes nothing for '{key}': give required: false and/or helpText")
        if key in seen:
            raise ValueError(f"payload.relax names '{key}' twice")
        if key in adds:
            raise ValueError(f"payload.relax names '{key}', which this blueprint's own fields add: declare it as it should be there")
        seen.add(key)


def _check_submission_hook(submission) -> None:
    if not isinstance(submission, dict) or not submission:
        raise ValueError("payload.submission must be an object with destination and/or kind")
    for key, value in submission.items():
        if key not in SUBMISSION_HOOK_VALUES:
            raise ValueError(f"payload.submission may set only {' and '.join(SUBMISSION_HOOK_VALUES)}, not {key!r}")
        if value not in SUBMISSION_HOOK_VALUES[key]:
            raise ValueError(f"payload.submission.{key} must be one of {', '.join(SUBMISSION_HOOK_VALUES[key])}")


class BlueprintParameter(_MarvinModel):
    """Something the workspace supplies when the blueprint is applied.

    A blueprint that hardcoded an entry-type slug would only be useful to whoever happened to name
    a type that way. A parameter asks instead: the catalog can demonstrate `entry_types` rules
    without presuming what anyone calls their content.
    """

    key: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    """Referenced as `{{key}}` in the blueprint's slug, name, description and payload."""

    label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    """What the UI asks."""

    kind: ParameterKind = "text"
    """`entry_type`/`collection`/`integration` are pickers validated against the workspace; the rest are free input."""

    required: bool = True
    default: str | None = None
    help: str = ""


class Blueprint(_MarvinModel):
    """One thing a workspace could create, described rather than created."""

    kind: BlueprintKind
    """What this blueprint builds."""

    slug: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    """Slug the created object gets, and the key the upsert dedupes on.

    An `event_subscription` has no slug of its own in the database, so there this is only the
    catalog identity — that upsert dedupes on (integration, event type, action) instead.
    """

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    """Human label, shown in the catalog."""

    description: str = ""
    """One line on what it is for — this is the discoverability, so it earns its place."""

    required: bool = False
    """True only when the source genuinely cannot work without it — an entry type an action reads or
    writes. Everything else is a suggestion the workspace may take or leave, and the two are listed
    separately: calling a preference a requirement tells someone their integration is broken when it
    is not. Core catalog blueprints are always suggestions."""

    category: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] = "General"
    """Groups the catalog. Core uses editorial/workflow-style categories; a provider's blueprints
    are filed under that provider so the catalog stays legible as providers multiply."""

    source: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] = CORE_SOURCE
    """`core`, or the slug of the provider that contributed it."""

    requires: list[str] = Field(default_factory=list)
    """Prerequisites as `kind:slug`. Mostly for provider bundles, where one blueprint genuinely
    depends on another the same provider brings; core blueprints ask via `parameters` instead."""

    parameters: list[BlueprintParameter] = Field(default_factory=list)
    """What the workspace fills in at apply time. `{{key}}` placeholders are substituted through
    the slug, name, description and payload."""

    payload: dict = Field(default_factory=dict)
    """The body handed to the creating repository — a CollectionCreate / EntryTypes /
    ScheduledTaskCreate shape, minus the workspace scoping the core adds. By kind:

    - `entry_fields`: `{"entry_type": "<slug or {{param}}>", "fields": [<schema field>, …], "submission": {…}?, "relax": […]?}` — fields
      appended to that existing type when their key is missing; existing fields are never changed, except by `relax`. The optional
      `submission` is the one hook a blueprint has on a form's settings: `{"destination": "audience" | "entries", "kind": "message" |
      "signup"}` (nothing else), set on a submittable type only for the keys the type doesn't already store, so a choice
      someone made is kept. The optional `relax` is the one hook on a field the type already has: a list of `{"key": "<field>",
      "required": false?, "helpText": "<text>"?}`, which can only loosen it (make a required field optional, replace its help text)
      and never changes anything else about it; a field the type lacks is skipped, a field that already matches is left. A blueprint
      that only sets submission settings or relaxes fields declares `fields: []`.
    - `incoming_webhook`: `{name?, description?, signature_scheme?, signature_header?,
      signing_secret_ref?}` — created disabled and without a token.
    - `workflow`: `{name?, definition: {trigger, conditions, actions, …}}` — created
      disabled, authored by whoever applies it.
    - `playbook`: `{"skill_md": "<SKILL.md text>", "files": {"references/x.md": "<text>"}}` — an integration's Playbook, created as a
      **draft** (never published) with its reference files. The SKILL.md `name` is the slug and starts with the provider's slug
      (checked in the catalog); text files only, capped, no scripts (`services/playbooks/blueprint.py`). Never required, no
      parameters."""

    @field_validator("requires")
    @classmethod
    def _validate_requires(cls, value: list[str]) -> list[str]:
        for req in value:
            kind, _, slug = req.partition(":")
            if kind not in REQUIREMENT_KINDS or not slug:
                raise ValueError(f"requirement must be '<{'|'.join(REQUIREMENT_KINDS)}>:<slug>', got {req!r}")
        return value

    @field_validator("payload")
    @classmethod
    def _payload_carries_no_scope(cls, value: dict) -> dict:
        # Scoping is the core's job. A blueprint that carried its own group_id could be applied into
        # the wrong workspace, so refuse the shape outright rather than silently dropping the key.
        for forbidden in ("group_id", "id"):
            if forbidden in value:
                raise ValueError(f"payload must not set {forbidden!r} — the workspace is supplied when the blueprint is applied")
        return value

    @model_validator(mode="after")
    def _payload_fits_kind(self):
        for forbidden in FORBIDDEN_PAYLOAD_KEYS.get(self.kind, ()):
            if forbidden in self.payload:
                raise ValueError(f"a {self.kind} blueprint must not set {forbidden!r}")
        if self.kind == "entry_fields":
            fields = self.payload.get("fields")
            submission = self.payload.get("submission")
            relax = self.payload.get("relax")
            if "relax" in self.payload:
                _check_relax(relax, {f.get("key") for f in fields if isinstance(f, dict)} if isinstance(fields, list) else set())
            if not self.payload.get("entry_type") or not isinstance(fields, list) or not (fields or submission or relax):
                raise ValueError(
                    "an entry_fields blueprint needs payload.entry_type and a non-empty payload.fields list (or payload.submission or payload.relax)"
                )
            if submission is not None:
                _check_submission_hook(submission)
        if self.kind == "workflow" and not isinstance(self.payload.get("definition"), dict):
            raise ValueError("a workflow blueprint needs payload.definition")
        if self.kind == "playbook":
            from marvin.services.playbooks.blueprint import payload_problem

            if self.required or self.parameters or self.requires:
                raise ValueError("a playbook blueprint is never required and takes no parameters or requirements")
            if self.payload.get("scope") == "system":
                raise ValueError("a system Playbook is listed in system_playbooks (or a plugin's playbooks), not in content: it is never an Add item")
            if problem := payload_problem(self.payload, self.slug):
                raise ValueError(problem)
        if self.kind == "wizard":
            from marvin.services.blueprints.wizards import payload_problem as wizard_problem

            if self.required or self.parameters or self.requires:
                raise ValueError("a wizard blueprint is never required and takes no parameters or requirements")
            if problem := wizard_problem(self.payload, self.slug):
                raise ValueError(problem)
        if self.kind == "record_type":
            from marvin.services.app_users.record_types import payload_problem as record_type_problem

            if self.required or self.parameters or self.requires:
                raise ValueError("a record_type blueprint is never required and takes no parameters or requirements")
            if problem := record_type_problem(self.payload, self.slug):
                raise ValueError(problem)
        if self.kind == "view":
            from marvin.services.blueprints.views import payload_problem as view_problem

            if self.required or self.parameters or self.requires:
                raise ValueError("a view blueprint is never required and takes no parameters or requirements")
            if problem := view_problem(self.payload, self.slug):
                raise ValueError(problem)
        return self


class BlueprintRead(Blueprint):
    """A catalog entry as the API returns it, with what this workspace can do about it."""

    available: bool = True
    """False when `requires` is unmet — shown, but not applicable."""

    missing_requirements: list[str] = Field(default_factory=list)
    """The unmet entries from `requires`, so the UI can say what is needed."""

    applied: bool = False
    """True when this workspace already has something with that slug — applying again is a no-op.
    A parameterised blueprint is judged by its defaults."""

    outdated: bool = False
    """An Update is worth offering (workflows and Playbooks): the state is `update`, `edited_update` or `differs`.
    Update replaces the workflow's steps and keeps whether it's on; for a Playbook it replaces the text and files and keeps its status."""

    state: Literal["current", "update", "edited", "edited_update", "differs"] | None = None
    """Where an applied workflow or Playbook stands against the provider's current version (None: not applied, or
    neither). `edited`/`edited_update`: changed in this workspace since it was installed; `differs`:
    installed before that was recorded, so an old version can't be told from an edit."""

    edited: bool = False
    """True for `edited` and `edited_update` — the workspace has changed it."""

    installed_id: UUID4 | None = None
    """A Playbook blueprint once applied: the id of the Playbook it made (the card links to it)."""

    installed_status: str | None = None
    """That Playbook's status. A new one is a `draft` until someone publishes it."""

    conflict: str | None = None
    """A Playbook blueprint whose name is taken by something else (a person's Playbook, any entry, one in the Trash): why Add is
    refused, in words the card shows in place of Add. None when it can be added or is already applied."""


class BlueprintApplyResult(_MarvinModel):
    """What applying one blueprint did."""

    slug: str
    kind: BlueprintKind
    created: bool
    """False when it already existed; the existing object is left exactly as it was."""

    updated: bool = False
    """True when an Update replaced an applied workflow's steps (or a Playbook's text and files) with the provider's current version."""

    needs_confirmation: bool = False
    """True when an Update was refused because it would replace changes made in this workspace; repeat it
    with `replace_edits` once the person has agreed."""

    detail: str = ""
    """Why nothing was created, when nothing was."""

    fits: bool = True
    """False when an entry type with this slug already exists but lacks fields the blueprint defines: it is a different thing under the
    same name, and left as it is. `detail` says which fields."""

    name: str = ""
    """The created object's name, after parameter substitution."""

    # Why nothing changed, for code that must not read it out of ``detail``'s wording (packages.py). Not part of the API.
    _left: Literal["exists", "current"] | None = PrivateAttr(default=None)

    @property
    def left(self) -> Literal["exists", "current"] | None:
        """``exists``: what is here was left as it is. ``current``: it already matches. None: neither."""
        return self._left

    def leave(self, why: Literal["exists", "current"], detail: str) -> None:
        self._left = why
        self.detail = detail
