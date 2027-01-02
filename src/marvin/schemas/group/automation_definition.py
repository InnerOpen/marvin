"""The ONE structural declaration of a Flavor B automation ``definition``.

Until now the ``definition`` was a raw, unvalidated ``dict`` at every layer — the API schema, the DB
column, and the engine — with a parallel hand-authored TypeScript interface in the SDK as a second,
drift-prone source of truth, and *zero* structure validation on create/update (any dict persisted).

This module makes a Pydantic **discriminated union** that single declaration:

  * triggers discriminate on ``type`` (event / manual / schedule / chained / on_error /
    incoming_webhook / mcp),
  * actions discriminate on ``kind`` (operation / entry / emit_event / handler / webhook) — one model
    per registered executor, its previously-implicit ``action.get(...)`` reads now typed fields,
  * conditions are a recursive leaf-or-group,
  * plus the optional target selector.

From it fall out: structural validation at the write boundary (see ``services/automation/validation``)
and a JSON Schema advertised by ``/api/automations/options`` that the builder + SDK mirror.

Two deliberate departures from the rest of Marvin's API models:

  * **snake_case, not camelCase.** The engine reads the stored definition by exact snake_case key
    (``action.get("entity_slug")``, ``trig.get("event")``), so — unlike ``_MarvinModel`` with its
    ``camelize`` alias — these models keep field names verbatim. They validate the definition; they do
    NOT re-serialize it (storage keeps the raw dict), so the engine is untouched.
  * **``extra="allow"``.** Validation gates the *shape it knows* (discriminators, required fields,
    types) but never rejects an unknown extra key, so advanced or forward-compatible definitions still
    save. The semantic "this won't match anything" checks stay advisory (``validation.py``).
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator


class _DefnBase(BaseModel):
    # snake_case verbatim (no camelize), lenient on unknown keys, accept field name or alias.
    model_config = ConfigDict(extra="allow", populate_by_name=True)


# ── Triggers (discriminated on `type`) ────────────────────────────────────────
class EventTrigger(_DefnBase):
    """Runs when a Marvin event fires: `event` is a triggerable event name. An entry event's entry is `entry.*`."""

    type: Literal["event"] = "event"
    event: str


class RunInput(_DefnBase):
    """One thing the person (or agent) running a manual workflow fills in, read as ${input.<name>}. `type`: text, textarea
    (several lines, for a written brief), number, choice (one of `options`), entry (an entry's id or slug — the run acts on it:
    ${entry.*}, entry steps) or asset (an asset's slug, id or link: `${input.<name>}` is its id)."""

    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    label: str | None = None
    type: Literal["text", "textarea", "number", "choice", "entry", "asset"] = "text"
    options: list[str] | None = None
    required: bool = True
    default: str | float | None = None
    description: str | None = None

    @model_validator(mode="after")
    def _choice_has_options(self):
        if self.type == "choice" and not self.options:
            raise ValueError(f"input “{self.name}” is a choice: give it options")
        if self.type == "choice" and self.default is not None and str(self.default) not in self.options:
            raise ValueError(f"input “{self.name}”: its default isn't one of its options")
        return self


class ManualTrigger(_DefnBase):
    """Runs only when someone presses Run (or the run_workflow tool or the API runs it). `inputs` are what the run asks
    for — ${input.<name>}; an `entry` input is the entry the run acts on."""

    type: Literal["manual"]
    inputs: list[RunInput] | None = None

    @model_validator(mode="after")
    def _inputs_are_distinct(self):
        names = [i.name for i in self.inputs or []]
        if len(names) != len(set(names)):
            raise ValueError("two run inputs have the same name")
        if sum(i.type == "entry" for i in self.inputs or []) > 1:
            raise ValueError("a run acts on one entry: at most one input of type entry")
        return self


class ScheduleTrigger(_DefnBase):
    """Runs on a schedule: `schedule_type` interval (`schedule_config.interval_seconds`), cron
    (`cron_expression`, `timezone`) or once (`run_at`, ISO 8601)."""

    type: Literal["schedule"]
    schedule_type: str | None = None
    schedule_config: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _cron_can_run(self):
        # A cron schedule the scheduler can't compute would be saved and then never run.
        if self.schedule_type == "cron":
            from marvin.services import cron

            config = self.schedule_config or {}
            problem = cron.problem(config.get("cron_expression"), config.get("timezone"))
            if problem:
                raise ValueError(problem)
        return self


class ChainedTrigger(_DefnBase):
    """Runs after another workflow ran: `automation` is its slug or id (omitted or "any": every workflow)."""

    type: Literal["chained"]
    automation: str | None = None  # target automation (slug/id); None/"any" = every automation


class OnErrorTrigger(_DefnBase):
    """Runs after another workflow failed: `automation` is its slug or id (omitted or "any": every workflow)."""

    type: Literal["on_error"]
    automation: str | None = None


class IncomingWebhookTrigger(_DefnBase):
    """Runs when an incoming webhook is called: `webhook` is its slug (omitted or "any": any). The body is `event.payload.*`."""

    type: Literal["incoming_webhook"]
    webhook: str | None = None  # target incoming-webhook slug; None/"any" = any webhook


class McpTrigger(_DefnBase):
    """Runs when an MCP host calls the workflow's own tool, `marvin_wf_<slug>`."""

    type: Literal["mcp"]


# kind literal → model, so the union and the drift test both read from one place.
TRIGGER_MODELS: dict[str, type[_DefnBase]] = {
    "event": EventTrigger,
    "manual": ManualTrigger,
    "schedule": ScheduleTrigger,
    "chained": ChainedTrigger,
    "on_error": OnErrorTrigger,
    "incoming_webhook": IncomingWebhookTrigger,
    "mcp": McpTrigger,
}

Trigger = Annotated[
    EventTrigger | ManualTrigger | ScheduleTrigger | ChainedTrigger | OnErrorTrigger | IncomingWebhookTrigger | McpTrigger,
    Field(discriminator="type"),
]


# ── Actions (discriminated on `kind`) — one model per registered executor ──────
class _StepBase(_DefnBase):
    """What every step shares: `when` runs it only if its conditions hold at that point of the run (they can read
    `steps.<id>.output.*` and `previous.*` as well as the event and the item) — false records the step as skipped
    and the run goes on, so two steps with opposite `when`s are an if/else."""

    when: list[Condition] | Condition | None = None


# What an operation step's `write_back` map may write (beside `metadata.<key>`). Named fields only: an item's other
# columns (its storage key, its workspace) are never an AI output's to change, and an entry's title or status would
# move its page or publish it — its typed fields go through a `set_data` step reading the output.
WRITEBACK_FIELDS: dict[str, frozenset[str]] = {
    "entry": frozenset({"summary", "tags"}),
    "asset": frozenset({"alt_text", "description", "name", "tags"}),
    "resource": frozenset({"description", "name", "tags"}),
}


def writeback_field_ok(kind: str, field: str) -> bool:
    """Whether `field` is one an operation step's `write_back` map may write on a `kind` (entry | asset | resource)."""
    if field.startswith("metadata.") and len(field) > len("metadata."):
        return kind in WRITEBACK_FIELDS
    return field in WRITEBACK_FIELDS.get(kind, frozenset())


class OperationAction(_StepBase):
    """Runs an AI operation (`op`: its slug) on the entry, or (`entity_type`) an asset | resource | form_submission. classify-form-submission
    reads the run's `${form_submission.*}`; its answer is for a `when` or a template. `op: "custom"` takes
    your own `prompt` (with ${…} templates) and `output_schema` (a JSON Schema object); `see` adds context: item,
    attachments, images, persona. `write_back`: true saves a built-in op's own fields on an entry; a map {output key:
    field} names them (entry summary/tags, asset alt_text/description/name/tags, resource description/name/tags,
    metadata.<key>)."""

    kind: Literal["operation"]
    op: str  # AI operation slug
    input: dict[str, Any] = Field(default_factory=dict)
    entity_type: str = "entry"  # unset: the target's or the triggering item's kind, else entry (a form op: form_submission)
    entity_id: str | None = None  # defaults to the run's $event.<entity_type>_id (a submission: ${form_submission.id})
    entity_slug: str | None = None  # preferred for webhook payloads; resolved at run time
    write_back: bool | dict[str, str] = False
    prompt: str | None = None  # op "custom" only: the instructions (≤ 8000 characters)
    output_schema: dict[str, Any] | None = None  # op "custom" only: the answer's JSON Schema (an object)
    see: list[Literal["item", "attachments", "images", "persona"]] | None = None  # op "custom" only; default ["item"]
    id: str | None = None  # addressable as $steps.<id>.output.*

    @field_validator("write_back")
    @classmethod
    def _write_back_fields(cls, value):
        if isinstance(value, dict):
            if not value:
                raise ValueError("write_back map is empty: name {output key: field}, or use true")
            unknown = sorted(f for f in value.values() if not any(writeback_field_ok(k, f) for k in WRITEBACK_FIELDS))
            if unknown:
                raise ValueError(
                    f"write_back can't write {', '.join(unknown)}: an entry takes summary, tags or metadata.<key>; an asset "
                    "alt_text, description, name, tags or metadata.<key>; a resource description, name, tags or metadata.<key>"
                )
        return value

    @model_validator(mode="after")
    def _custom_prompt(self):
        from marvin.services.ai.operations.custom import CUSTOM_OP, MAX_PROMPT_CHARS, schema_problems

        if self.op != CUSTOM_OP:
            if self.prompt is not None or self.output_schema is not None or self.see is not None:
                raise ValueError('prompt, output_schema and see go with op "custom" only')
            return self
        if not (self.prompt or "").strip():
            raise ValueError('op "custom" needs a prompt: the instructions for the AI')
        if len(self.prompt or "") > MAX_PROMPT_CHARS:
            raise ValueError(f"prompt is longer than {MAX_PROMPT_CHARS} characters")
        if problems := schema_problems(self.output_schema):
            raise ValueError("; ".join(problems))
        if self.write_back is True:
            raise ValueError("a custom prompt has no fields of its own to write: give write_back a map {output key: field}")
        return self


class EntryAction(_StepBase):
    """Changes an entry without AI — status, collections, metadata/data, a review request — or creates one.
    `create` takes (`entry_type` slug, `title`, `data`, `metadata`, `status` inbox|draft; output
    entry_id/slug). `trash` / `restore` also act on an asset or a resource (`entity_type`; unset, the kind of the
    target's or the triggering item): `entity_slug` / `entity_id`, else the current one — never `entity_query`."""

    kind: Literal["entry"]
    op: Literal[
        "publish",
        "unpublish",
        "archive",
        "trash",
        "restore",
        "add_to_collection",
        "remove_from_collection",
        "set_metadata",
        "set_data",
        "request_review",
        "attach_asset",
        "create",
    ]
    entity_type: Literal["entry", "asset", "resource"] = "entry"  # trash / restore also act on an asset or resource
    entity_id: str | None = None
    entity_slug: str | None = None
    entity_query: dict[str, Any] | None = None  # find exactly one entry (target-selector vocabulary; values may be templates)
    if_none: Literal["fail", "skip"] | None = None  # entity_query matched nothing: fail the step (unset/"fail") or skip it quietly
    collection_id: str | None = None  # for add_to_collection / remove_from_collection…
    collection_slug: str | None = None  # …preferred: a collection slug/name (may be a $event.* template)
    metadata: dict[str, Any] | None = None  # for set_metadata: keys merged into metadata_json (values may be templates)
    data: dict[str, Any] | None = None  # for set_data: schema fields merged into data_json (validated; values may be templates)
    asset: str | None = None  # for attach_asset: the asset's id or slug (may be a template to a step's asset)
    role: str | None = None  # for attach_asset: the role to link it in (hero, cover…)
    reason: str | None = None  # for request_review: why it needs review, added to metadata_json.review_reasons (may be a template)
    entry_type: str | None = None  # for create: the new entry's type (a slug; may be a template)
    title: str | None = None  # for create (may be a template)
    status: Literal["inbox", "draft"] | None = None  # for create: default draft; publishing is a following publish step
    id: str | None = None

    @model_validator(mode="after")
    def _create_shape(self):
        if self.op == "create":
            if not (self.entry_type or "").strip() or not (self.title or "").strip():
                raise ValueError("create needs an entry_type (slug) and a title")
            if self.entity_id or self.entity_slug or self.entity_query:
                raise ValueError("create makes a new entry: drop entity_id / entity_slug / entity_query")
        elif self.entry_type is not None or self.title is not None or self.status is not None:
            raise ValueError("entry_type, title and status go with op create only")
        return self

    # Shapes that can only fail at run time are refused here, so the REST write gate (422) and an agent's draft
    # name them with their path (actions[0].entity_type) — see services/automation/actions/entry.py.
    @field_validator("entity_type")
    @classmethod
    def _item_ops_only(cls, value: str, info: ValidationInfo) -> str:
        op = info.data.get("op")  # absent when `op` itself failed — that error stands alone
        if op is not None and value != "entry" and op not in ("trash", "restore"):
            raise ValueError(f"only trash and restore act on an {value}; “{op}” acts on entries (drop entity_type)")
        return value

    @field_validator("entity_query")
    @classmethod
    def _entity_query_finds_entries(cls, value: dict[str, Any] | None, info: ValidationInfo) -> dict[str, Any] | None:
        kind = info.data.get("entity_type", "entry")
        if value is not None and kind != "entry":
            raise ValueError(
                f"entity_query finds entries only — a {kind} step acts on the current {kind} (an asset/resource target's "
                f"row, or the triggering one), or one named by entity_slug / entity_id"
            )
        return value


class EmitEventAction(_StepBase):
    """Sends a Marvin event (`event`: an emittable event name) for other workflows and subscribers. A workspace's own
    `custom.<name>` event carries `payload` (its registered fields, values may be templates) and an optional `message`."""

    kind: Literal["emit_event"]
    event: str  # internal event name to re-emit
    entity_id: str | None = None
    payload: dict[str, Any] | None = None  # custom.<name> events: {field: value}, held to the event's registered fields
    message: str | None = None  # custom.<name> and site events: the event's text (may be a template)
    id: str | None = None


MAX_CHOICES = 8
MAX_APPROVAL_FIELDS = 4
MAX_FIELD_TEXT = 20_000  # characters of one box (a whole image prompt fits)
FIELD_NAME = r"^[a-z][a-z0-9_]{0,39}$"


class ApprovalField(_DefnBase):
    """A box the approver may change before approving: `value` (a template) is the text it starts with, as the steps
    after it would use it. Approving gives ${steps.<id>.output.fields.<name>}: the text as approved, else as asked."""

    name: str = Field(pattern=FIELD_NAME)
    label: str | None = Field(default=None, max_length=80)
    type: Literal["text", "textarea"] = "textarea"
    value: str = ""
    max_length: int = Field(default=MAX_FIELD_TEXT, ge=1, le=MAX_FIELD_TEXT)  # how long a changed text may be
    required: bool = True  # a changed text may not be blank


class ApprovalAction(_StepBase):
    """Waits for a person to approve or deny. The run parks here, `approvers` (members at that workspace role or above)
    are asked `message` (`detail`: the long part, folded under it), and the run goes on once one decides, or it expires,
    with ${steps.<id>.output.decision}: approved | denied | expired | stale (the entry changed since). An integration
    action that requires approval may follow it (it runs only when approved). `choices` (2–8 labels, or a template to a
    list) asks them to pick one: .choice (the label) and .choice_index (from 0); denying picks none. `image`: a picture
    (or a recorded take, played) shown with the question, a template to an asset URL (${steps.cover.output.images.0.asset.url},
    ${entry.image}). `fields`: boxes changeable before approving (.fields.<name>, .edited); `redo`: the choice whose
    changes start the next try; `approved_when`: go on unasked."""

    kind: Literal["approval"]
    message: str  # what the approvers are asked (templates allowed)
    detail: str | None = None  # the long part, shown folded under the message (templates allowed)
    approvers: Literal["editor", "admin"] = "editor"
    expires_in_hours: int = Field(default=72, ge=1, le=720)
    choices: list[str] | str | None = None  # 2–8 labels, or one template to a list
    # A picture (or a sound, played) shown with the question: a template to an asset URL (${steps.cover.output.images.0.asset.url}, ${entry.image}).
    image: str | None = None
    fields: list[ApprovalField] | None = Field(default=None, max_length=MAX_APPROVAL_FIELDS)
    redo: str | None = None  # the choice that makes it again (a Redo): its changed boxes go to the next approval
    approved_when: list[Condition] | Condition | None = None
    id: str | None = None

    @field_validator("choices")
    @classmethod
    def _two_to_eight_choices(cls, value):
        if isinstance(value, list) and not 2 <= len(value) <= MAX_CHOICES:
            raise ValueError(f"choices needs 2 to {MAX_CHOICES} to pick from (or a template to a list)")
        return value

    @field_validator("fields")
    @classmethod
    def _names_once(cls, value):
        names = [f.name for f in value or []]
        if len(names) != len(set(names)):
            raise ValueError("each of an approval's fields needs its own name")
        return value

    @model_validator(mode="after")
    def _redo_is_a_choice(self):
        if self.redo is not None and isinstance(self.choices, list) and self.redo not in self.choices:
            raise ValueError(f"redo must be one of the choices ({', '.join(self.choices)}), not “{self.redo}”")
        if self.redo is not None and not self.fields:
            raise ValueError("redo carries changed fields to the next try: give the step `fields`")
        return self


MAX_AGENT_PLAYBOOKS = 3
AGENT_DEFAULT_STEPS = 8
AGENT_MAX_STEPS = 15
MAX_AGENT_MESSAGE = 8000


class AgentAction(_StepBase):
    """Runs a named agent on a job. `agent` is its slug; it works alone, with its own tools, permissions and Playbooks
    (`playbooks`: up to 3 more, loaded in full), on `message` (templates allowed), and what it writes lands as drafts.
    `on_entry` (default true) tells it which entry the run is about. Not inside repeat or parallel. The `agent` note has the
    output and the rules."""

    kind: Literal["agent"]
    agent: str = Field(min_length=1)
    message: str
    playbooks: list[str] = Field(default_factory=list, max_length=MAX_AGENT_PLAYBOOKS)
    max_steps: int = Field(default=AGENT_DEFAULT_STEPS, ge=1, le=AGENT_MAX_STEPS)
    on_entry: bool = True
    # Check its work before it finishes (services/ai/work_check.py), even when the agent itself doesn't. Off by default.
    check_work: bool = False
    id: str | None = None

    @field_validator("message")
    @classmethod
    def _message_given(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("an agent step needs a message: the job the agent is given")
        if len(value) > MAX_AGENT_MESSAGE:
            raise ValueError(f"the message is {len(value)} characters; keep it under {MAX_AGENT_MESSAGE}")
        return value


def _no_agent_step(steps: Any, where: str) -> None:
    """An agent step runs the AI loop for as long as its tools take: not once per item of a repeat or inside a branch."""
    if isinstance(steps, list) and any(isinstance(s, dict) and s.get("kind") == "agent" for s in steps):
        raise ValueError(f"an agent step can't run inside {where}: put it before or after, and pass what it needs in its message")


class HandlerAction(_StepBase):
    """Runs an allowlisted internal job (`task`), e.g. request_site_rebuild."""

    kind: Literal["handler"]
    task: str  # allowlisted scheduled-task handler
    config: dict[str, Any] = Field(default_factory=dict)
    id: str | None = None


class WebhookAction(_StepBase):
    """Calls a saved outgoing webhook (`webhook_id`) or a raw `url` with a JSON `body`.
    `idempotency_key` (a template, e.g. handoff-${entry.id}) makes the call once: the same key again at this webhook
    within `idempotency_window_hours` (default 24) calls nothing and reuses the first call's output."""

    kind: Literal["webhook"]
    webhook_id: str | None = None  # a configured workspace webhook…
    url: str | None = None  # …or (advanced) a raw url
    method: str | None = None  # raw-url form only: GET | POST (default) | PUT | PATCH | DELETE
    body: dict[str, Any] = Field(default_factory=dict)
    secret_ref: str | None = None  # optional secret ref, sent as `Authorization: <auth_scheme> <secret>`
    auth_scheme: str | None = None  # Bearer (default) | Token | … — some APIs (Buttondown) reject Bearer
    idempotency_key: str | None = None  # a template: the same key at this webhook within the window is not called again
    idempotency_window_hours: int | None = Field(default=None, ge=1, le=720)  # how long a key counts (default 24)
    id: str | None = None


class IntegrationAction(_StepBase):
    """Runs a connected integration's action with `args`. `integration`: its slug, `action`: the action key — or,
    with `capability` instead of `action`, whichever of its actions offers that (`notify`: `title`, `body`). An image.*
    action's pictures are kept as assets (output `images: [{asset}]`); `attach_as` links them to the run's entry, `tags` tags them.
    `source` (an image.* action that works on a picture, e.g. image.edit) is that picture, as a media step's source: it
    is passed as image_b64 and the result is kept as a version of it. `idempotency_key` (a template, e.g.
    handoff-${entry.id}) makes the call once: the same key for this action within `idempotency_window_hours` (default 24)
    calls nothing and reuses the first call's output; a failed call doesn't count, so a retry still makes it.
    `capability: "social.post"` posts to social networks and needs an Approval step before it; with no `integration` it
    posts to every connected network (see the guide's `social` section). Engagement (`social.reply`, `social.like`…) names its `integration` and,
    for reply, message, repost and delete_comment, needs the Approval step too."""

    kind: Literal["integration"]
    integration: str | None = None  # the workspace integration's slug; left out only by a capability step, for every integration that can
    action: str | None = None  # the provider action key…
    capability: str | None = None  # …or a capability it offers (`notify`), whatever the provider
    args: dict[str, Any] = Field(default_factory=dict)  # values may be templates; result → $steps.<id>.output
    per_network: dict[str, dict[str, Any]] | None = None  # social.post: arguments for one network, over `args` ({"bluesky": {"text": …}})
    fail_on_error: bool = True  # on every integration: false = a failed network is output (failed_count), not a failed step
    # An image.* action's pictures are kept as assets (output `images: [{asset}]`); attach_as links them to the run's
    # entry in this role.
    attach_as: str | None = None
    tags: list[str] | None = None  # …and these tags put on them
    source: str | None = None  # the picture an image.* action works on (an asset, ${entry.image}, role:<role>, a step's)
    references: list[str] | str | None = None  # more pictures an image.* action goes by (each as `source`; up to 16) — the cast's masters
    idempotency_key: str | None = None  # a template: the same key for this action within the window is not called again
    idempotency_window_hours: int | None = Field(default=None, ge=1, le=720)  # how long a key counts (default 24)
    id: str | None = None

    @model_validator(mode="after")
    def _action_or_capability(self):
        if not (self.action or self.capability):
            raise ValueError("an integration step needs `action` (the provider action key) or `capability` (e.g. notify)")
        if not self.integration and self.action:
            raise ValueError("an integration step needs `integration` (the integration's slug); only a `capability` step may leave it out")
        return self


# What each media op takes beside source / attach_as — the media step's executor reads the same table
# (services/automation/actions/media.py).
MEDIA_GRADE_SETTINGS = ("brightness", "contrast", "saturation", "warmth", "vignette")
"""A grade's free settings (services/ai/media/transforms.py GRADE_SETTINGS has their ranges): over its preset's, or alone."""
MEDIA_FOCUS_PATTERN = r"^\s*(center|subject|([01](\.\d+)?|\.\d+)\s*,\s*([01](\.\d+)?|\.\d+))\s*$"
"""A crop's focus: center, subject, or a fixed point "x,y" (0..1 from the left and from the top)."""
MEDIA_OP_ARGS: dict[str, tuple[str, ...]] = {
    "resize": ("width", "height", "fit", "format", "quality"),
    "crop": ("aspect", "focus", "format", "quality"),
    "convert": ("format", "quality"),
    "grade": ("preset", *MEDIA_GRADE_SETTINGS, "format", "quality"),
    "inspect": (),
    "palette": ("colors",),
    "render": ("template", "html", "width", "height", "fields", "images", "format", "quality"),
    "extract_text": ("ocr",),
    "pages": ("page", "count", "width", "format", "quality"),
    "find_sensitive": ("find",),
    "redact": ("boxes", "find", "format", "quality"),
    "zip": ("files", "name"),
    "watermark": ("text", "logo", "position", "opacity", "size", "format", "quality"),
}
MEDIA_ARG_FIELDS = (
    *(
        "width",
        "height",
        "fit",
        "aspect",
        "focus",
        "format",
        "quality",
        "preset",
        *MEDIA_GRADE_SETTINGS,
        "colors",
        "template",
        "html",
        "fields",
        "images",
    ),
    *("ocr", "page", "count", "find", "boxes", "files", "name", "text", "logo", "position", "opacity", "size"),
)
MEDIA_ASPECT_PATTERN = r"^\s*[1-9]\d{0,2}\s*[:x/]\s*[1-9]\d{0,2}\s*$"


class MediaAction(_StepBase):
    """Makes an image from an image or a PDF page, or reads one (facts, colours, text). `resize`, `crop`, `convert` and `grade` save a
    NEW asset (the original is never changed) with its lineage and return `asset` {id, slug, url, width, height}; the
    same op on the same picture reuses it. `inspect` returns width, height, orientation, aspect, sharpness; `palette`
    returns colors. `render` fills a template (`template`: a built-in one, or the step's own `html`) with `fields` and
    `images` and screenshots it into a new asset. `source`: an asset id or slug (default ${asset.id}), ${steps.<id>.output.asset.id}, or role:<role>
    (the entry's asset in that role). `attach_as` links the new asset to the run's entry in that role. `extract_text`
    reads a PDF's text page by page (a scanned page, or a picture, by the vision model: `ocr`); `pages` saves PDF pages
    as pictures; `find_sensitive` lists faces, plates and personal text (vision); `redact` blurs them (or `boxes`); `zip`
    bundles `files` (entries with their files, or assets) and a manifest.json into a new ZIP asset; `watermark` lays
    `text` and/or a `logo` over a copy (position, opacity, size)."""

    kind: Literal["media"]
    op: Literal[
        "resize", "crop", "convert", "grade", "inspect", "palette", "render", "extract_text", "pages", "find_sensitive", "redact", "zip", "watermark"
    ]
    source: str | None = None  # default ${asset.id}
    width: int | None = Field(default=None, ge=1, le=10_000)  # resize: at most this wide (never upscales)
    height: int | None = Field(default=None, ge=1, le=10_000)  # resize: at most this tall
    fit: Literal["inside", "cover"] | None = None  # resize: inside (default) keeps it all; cover fills width × height
    aspect: str | None = Field(default=None, pattern=MEDIA_ASPECT_PATTERN)  # crop: 1:1, 4:5, 16:9…
    # crop: center (default); subject asks a vision model where the subject is; "x,y" (0..1) keeps that point, e.g. 0.5,0.3
    focus: str | None = Field(default=None, pattern=MEDIA_FOCUS_PATTERN)
    format: Literal["jpeg", "png", "webp", "pdf"] | None = None  # convert; re-encodes any op that makes an image; pdf: a printed render
    quality: int | None = Field(default=None, ge=1, le=100)  # jpeg / webp quality (default 90)
    preset: str | None = None  # grade: a colour preset (built-in or the workspace's)
    # grade: free settings, over the preset's or alone. Factors, 1 = as it is (1.1 = 10% more); warmth > 1 warms, < 1 cools
    brightness: float | None = Field(default=None, ge=0, le=3)
    contrast: float | None = Field(default=None, ge=0, le=3)
    saturation: float | None = Field(default=None, ge=0, le=3)
    warmth: float | None = Field(default=None, ge=0.5, le=1.5)
    vignette: float | None = Field(default=None, ge=0, le=1)  # grade: how much the corners darken (0 none, 1 black)
    colors: int | None = Field(default=None, ge=1, le=16)  # palette: how many (default 5)
    template: str | None = None  # render: a built-in template (card, quote, poster, trading-card, meme, side-by-side, comic-4, newspaper)
    html: str | None = Field(default=None, max_length=200_000)  # render: or the step's own HTML/CSS ({{ fields.x }}, {{ images.y }})
    fields: dict[str, Any] | None = None  # render: the template's text (templates allowed)
    # render: picture name → an asset (id, slug, URL, ${steps.<id>.output.asset.id}, role:<role>) — or a list of them, or a
    # collect step's ${steps.<id>.output.rows} (the grid and moodboard templates)
    images: dict[str, str | list[str]] | None = None
    ocr: Literal["auto", "never"] | None = None  # extract_text: read a scanned page or a picture with the vision model (auto)
    page: int | None = Field(default=None, ge=1, le=10_000)  # pages: the first page to save (default 1)
    count: int | None = Field(default=None, ge=1, le=10)  # pages: how many from `page` (default 1)
    find: list[Literal["face", "plate", "text"]] | None = None  # find_sensitive / redact: what to look for (default all)
    boxes: list[Any] | str | None = None  # redact: regions [{box: [x, y, w, h]}] or boxes (0..1), e.g. ${steps.x.output.regions}
    files: list[Any] | str | None = None  # zip: a gather step's rows (entries bring their files) or assets, e.g. ${steps.x.output.rows}
    name: str | None = Field(default=None, max_length=200)  # zip: the archive's name (templates allowed)
    text: str | None = Field(default=None, max_length=200)  # watermark: its text (templates allowed, e.g. © ${site.url})
    logo: str | None = None  # watermark: a picture laid over it too (an asset id or slug — a transparent PNG)
    position: Literal["bottom-right", "bottom-left", "top-right", "top-left", "center", "tiled"] | None = None  # watermark
    opacity: int | None = Field(default=None, ge=1, le=100)  # watermark: percent (default 60)
    size: int | None = Field(default=None, ge=1, le=100)  # watermark: its width, percent of the picture's (default 25)
    attach_as: str | None = None  # link the new asset to the run's entry in this role
    attach_to: str | None = None  # …or to this entry (id or slug; e.g. ${steps.draft.output.entry_id}, one the run created)
    tags: list[str] | None = None  # tag the new asset (e.g. web-sizes), so the library and smart collections can find them
    id: str | None = None

    @model_validator(mode="after")
    def _op_shape(self):
        takes = MEDIA_OP_ARGS[self.op]
        stray = [k for k in MEDIA_ARG_FIELDS if getattr(self, k) is not None and k not in takes]
        if stray:
            raise ValueError(
                f"{', '.join(stray)} {'goes' if len(stray) == 1 else 'go'} with another op: {self.op} takes {', '.join(takes) or 'nothing'}"
            )
        if self.op == "watermark" and not (self.text or self.logo):
            raise ValueError("a watermark needs text or a logo")
        if self.format == "pdf" and self.op != "render":
            raise ValueError("format pdf is for a render (printed to a PDF); an image op makes jpeg, png or webp")
        if self.op == "resize" and not (self.width or self.height):
            raise ValueError("resize needs a width or a height")
        if self.op == "resize" and self.fit == "cover" and not (self.width and self.height):
            raise ValueError("fit cover needs both a width and a height")
        if self.op == "crop" and not self.aspect:
            raise ValueError("crop needs an aspect like 1:1, 4:5 or 16:9")
        if self.op == "convert" and not self.format:
            raise ValueError("convert needs a format: jpeg, png or webp")
        if self.op == "grade" and not (self.preset or "").strip() and all(getattr(self, k) is None for k in MEDIA_GRADE_SETTINGS):
            raise ValueError(f"grade needs a preset or a setting ({', '.join(MEDIA_GRADE_SETTINGS)})")
        if self.op == "render":
            if bool(self.template) == bool(self.html):
                raise ValueError("render needs a template (a built-in one) or its own html — one of them")
            if self.source:
                raise ValueError("render takes its pictures in `images` (name → asset), not `source`")
        if self.attach_to and not self.attach_as:
            raise ValueError("attach_to names the entry to link the new asset to: it goes with attach_as (the role)")
        if self.op in ("inspect", "palette") and (self.attach_as or self.tags):
            raise ValueError(f"{self.op} makes no image, so there is nothing to attach_as or tag")
        return self


class CollectAction(_StepBase):
    """Gathers the entries, assets or resources a query matches into one output (many → one). For a digest, a report, a
    contact sheet: `entity` and `query` are a target's (dates may be relative: -7d, now); output `rows` (each
    like ${entry.*} / ${asset.*}, plus any extra `fields` paths such as data.body), `count`, `total`, and `text` — a ready
    list for an AI prompt. Asset queries leave versions out unless they ask, as targets do. `only_invalid` (entries) keeps
    the ones breaking their type's current rules, each with `problem`."""

    kind: Literal["collect"]
    entity: Literal["entry", "asset", "resource"] = "entry"
    query: dict[str, Any] = Field(default_factory=dict)
    fields: list[str] | None = None  # extra paths per row beyond the defaults, e.g. data.body, metadata.price
    limit: int = Field(default=25, ge=1, le=250)  # at most this many rows (the target cap)
    only_invalid: bool = False  # entries: only those breaking their type's current rules, each with its `problem`
    id: str | None = None


class FetchAction(_StepBase):
    """Reads a web address, or checks the links in a text — public addresses only. `url`: output `status`, `ok`,
    `content_type`, `title`, `text` and `json` (an API's answer), and with `find` (phrases, any case) `found`; `links`
    (a text, e.g. ${entry.data.body}; relative links resolve against `base`, default the site URL): output `checked`,
    `broken` [{url, status, error}], `broken_count` and `text`. A dead link or server is output, never a failed step; a
    dry run doesn't fetch."""

    kind: Literal["fetch"]
    url: str | None = None
    method: Literal["GET", "HEAD"] = "GET"
    find: str | list[str] | None = None  # phrases to look for on the page, ignoring case → output `found`
    links: str | None = None
    base: str | None = None
    id: str | None = None

    @model_validator(mode="after")
    def _one_mode(self):
        if bool(self.url) == (self.links is not None):
            raise ValueError("a fetch step takes `url` (one address) or `links` (a text whose links to check)")
        return self


class RequestAction(_StepBase):
    """Calls any web API. Later steps read its answer. `url`, `method` (GET default; POST, PUT, PATCH, DELETE,
    HEAD), `query` (added to the address), `headers` ({{SLUG}} secrets resolve) and `body` (JSON by default; `body_type`
    form or text). `secret_ref` sends
    `Authorization: <auth_scheme> <secret>` (Bearer default; Basic encodes a "user:password" secret). Public addresses
    only. `retries` (0–3) repeats a network blip, 429 or 5xx. A non-2xx fails the step unless `fail_on_error: false`.
    Output `status`, `ok`, `content_type`, `headers`, `json`, `text`, `url`. `idempotency_key` calls once per window, as
    on a webhook step. A dry run shows the request without sending it. Needs an admin's role, like a webhook step."""

    kind: Literal["request"]
    url: str = Field(min_length=1)
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"] = "GET"
    query: dict[str, Any] | None = None  # added to the address, URL-encoded (templates allowed)
    headers: dict[str, str] | None = None  # templates and {{SLUG}} secret references allowed
    body: Any = None  # an object/list (sent as JSON), a form's fields, or text — see body_type
    body_type: Literal["json", "form", "text"] = "json"
    secret_ref: str | None = None  # a workspace secret, sent as `Authorization: <auth_scheme> <secret>`
    auth_scheme: str | None = None  # Bearer (default) | Token | Basic (a "user:password" secret) | …
    retries: int = Field(default=0, ge=0, le=3)  # repeat a network blip, a 429 or a 5xx, after 1s, 2s, 4s
    timeout_seconds: int = Field(default=15, ge=1, le=60)
    fail_on_error: bool = True  # false: a non-2xx answer is output (ok false) instead of a failed step
    idempotency_key: str | None = None  # a template: the same key to this address within the window is not called again
    idempotency_window_hours: int | None = Field(default=None, ge=1, le=720)  # how long a key counts (default 24)
    id: str | None = None

    @model_validator(mode="after")
    def _body_fits(self):
        if self.body is not None and self.method in ("GET", "HEAD"):
            raise ValueError(f"a {self.method} request sends no body: use `query` for its parameters, or another method")
        if self.body_type == "form" and self.body is not None and not isinstance(self.body, dict):
            raise ValueError("a form body is an object of field → value")
        return self


class SchemaCheckAction(_StepBase):
    """Checks a JSON document against a JSON Schema and reports what doesn't fit. `document`: usually an earlier step's
    parsed answer (${steps.<id>.output.json} of a fetch step) or any template; a string holding a JSON object or array is
    read as JSON text. The schema: `schema` inline (an object, or a template giving one) or `schema_resource` (a resource,
    id or slug, whose metadata.schema holds it). Output `valid`, `errors` [{path, message}] (at most `max_errors`, default
    20, up to 50), `error_count`, `truncated` and `text`. An invalid document is output for a `when`, never a failed step,
    unless `fail_on_invalid`. A malformed inline schema is refused when the workflow is saved; documents over 100 KB are
    reported, not checked."""

    kind: Literal["schema_check"]
    document: Any
    schema_: dict[str, Any] | bool | str | None = Field(default=None, alias="schema")
    schema_resource: str | None = None
    fail_on_invalid: bool = False
    max_errors: int = Field(default=20, ge=1, le=50)
    id: str | None = None

    @model_validator(mode="after")
    def _one_schema(self):
        if (self.schema_ is not None) == bool(self.schema_resource):
            raise ValueError("a schema_check step takes `schema` (the JSON Schema) or `schema_resource` (a resource that holds it), one of them")
        # An inline schema is checked as it is written; a template's (a string) when the step runs.
        if isinstance(self.schema_, dict | bool):
            from marvin.services.automation.actions.schema_check import schema_problem

            if problem := schema_problem(self.schema_):
                raise ValueError(f"not a valid JSON Schema: {problem}")
        return self


class EmailAction(_StepBase):
    """Emails a member of the workspace — never an outside address. `to` (a user id or email: ${member.id}), `subject`,
    `body` (markdown), optional `heading`, `button_text` + `button_link`, `once_per`. Sent once per event; the workflow
    guide's `email` section has the rules. Output `sent`, `to`, `name`, `role`, `subject`."""

    kind: Literal["email"]
    to: str
    subject: str = Field(min_length=1, max_length=400)
    body: str = Field(min_length=1, max_length=40_000)
    heading: str | None = Field(default=None, max_length=400)
    button_text: str | None = Field(default=None, max_length=120)
    button_link: str | None = Field(default=None, max_length=2000)
    once_per: str | None = Field(default=None, max_length=300)
    id: str | None = None

    @model_validator(mode="after")
    def _button_pair(self):
        if bool(self.button_text) != bool(self.button_link):
            raise ValueError("a button needs both `button_text` and `button_link`")
        return self


class AlertAction(_StepBase):
    """Alerts the owners and admins. `level`: info (default), warning or error. `title` and `message` (optional) are what it
    says up front; `details` (optional: text, or a template to a list or an object) is what it opens to. The bell shows it,
    and Notifications sends it where "Sent by a workflow" alerts go. `link`: an admin path or a web address (default the
    workflow's runs). `idempotency_key` sends once per key within `idempotency_window_hours`. Output `sent`, `title`, `channels`."""

    kind: Literal["alert"]
    title: str = Field(min_length=1, max_length=200)
    level: Literal["info", "warning", "error"] = "info"
    message: str | None = Field(default=None, max_length=1500)
    details: Any = None
    link: str | None = Field(default=None, max_length=2000)
    idempotency_key: str | None = None  # a template: the same key from this workflow within the window sends nothing
    idempotency_window_hours: int | None = Field(default=None, ge=1, le=720)  # how long a key counts (default 24)
    id: str | None = None


class SnapshotAction(_StepBase):
    """Keeps a version of an entry and puts it back (`op` capture | restore). It acts on the triggering entry, or `entity_id` / `entity_slug`."""

    kind: Literal["snapshot"]
    op: Literal["capture", "restore"] = "capture"
    label: str | None = Field(default=None, max_length=100)
    snapshot: str | None = None
    parts: list[Literal["content", "collections", "assets", "status"]] | None = None
    entity_id: str | None = None
    entity_slug: str | None = None
    id: str | None = None

    @model_validator(mode="after")
    def _shape(self):
        if self.op == "capture" and (self.snapshot is not None or self.parts is not None):
            raise ValueError("snapshot and parts go with op restore")
        if self.op == "restore" and self.parts is not None and not self.parts:
            raise ValueError("parts is empty: name content, collections, assets or status — or leave it out for the first three")
        return self


class RecordAction(_StepBase):
    """A site person's own record, for the person who started the run. That person is a site account, or a member on an
    app_record_saved / app_record_deleted / app_file_uploaded event; a run with no person is refused. `op` read | update | attach_file.
    `record`: the record's id (default: the record the event is about); `type`: its record type's slug, checked. update: `data`, field
    keys and values merged over the record's, validated against its type. attach_file: `source` (an asset an earlier step of this run
    made) or `image_b64` with `content_type`, copied into the person's PRIVATE files (only they can download it) and named in `field`
    (an asset or asset-list field); `name` is the file's name. Nothing is ever made public."""

    kind: Literal["record"]
    op: Literal["read", "update", "attach_file"]
    record: str | None = None  # the record's id (may be a template); default the event's record (app_record_saved)
    type: str | None = None  # the record type's slug: a record of another type is not found
    data: dict[str, Any] | None = None  # update: field keys and values (templates allowed), merged over the record's own
    field: str | None = None  # attach_file: the asset / asset-list field that takes the file
    source: str | None = None  # attach_file: an asset an earlier step of this run made (e.g. ${steps.edit.output.images.0.asset.id})
    image_b64: str | None = None  # attach_file: base64 bytes from an earlier step (or a data: URI), instead of source
    content_type: str | None = None  # attach_file with image_b64: the bytes' type, e.g. image/png
    name: str | None = Field(default=None, max_length=255)  # attach_file: the file's name (default the asset's)
    id: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _needs_op(cls, value):
        if isinstance(value, dict) and value.get("op") in (None, ""):
            raise ValueError("a record step needs op: read, update or attach_file")
        return value

    @model_validator(mode="after")
    def _shape(self):
        for op, keys in (("update", ("data",)), ("attach_file", ("field", "source", "image_b64", "content_type", "name"))):
            if self.op != op and (extra := [k for k in keys if getattr(self, k) is not None]):
                raise ValueError(f"{', '.join(extra)} {'goes' if len(extra) == 1 else 'go'} with op {op} only")
        if self.op == "update" and not self.data:
            raise ValueError("update needs `data`: the record type's field keys and their new values")
        if self.op == "attach_file":
            if not (self.field or "").strip():
                raise ValueError("attach_file needs `field`: the record type's asset or asset-list field that takes the file")
            if bool(self.source) == bool(self.image_b64):
                raise ValueError("attach_file needs `source` (an asset) or `image_b64` (with content_type), one of the two")
        return self


class DeleteEntriesAction(_StepBase):
    """Deletes many entries at once. `query` is an entry query, as a collect step's (templates allowed; it must narrow by
    type, fields, entries, a collection, tags, text or where). `mode` preview (the default) counts them by
    type and changes nothing; trash moves them to the Trash (restorable); permanent deletes them for good (the workflow's
    author must be ADMIN/OWNER: put an approval with approvers admin before it). A delete needs `confirm_total`, the
    preview step's total (${steps.<id>.output.total}): when the query no longer selects that many, it fails and deletes
    nothing. No entry_trashed / entry_deleted per entry; one entries_bulk_deleted."""

    kind: Literal["delete_entries"]
    query: dict
    mode: Literal["preview", "trash", "permanent"] = "preview"
    confirm_total: int | str | None = None
    description: str | None = Field(default=None, max_length=300)
    id: str | None = None

    @model_validator(mode="after")
    def _confirmed(self):
        if self.mode != "preview" and self.confirm_total in (None, ""):
            raise ValueError("a trash or permanent delete needs confirm_total: the preview step's total (${steps.<id>.output.total})")
        return self


class CreateEntriesFromTemplateAction(_StepBase):
    """Makes an entry per picture with a type's template. (services/entries/templates.py) `assets` is a list
    of asset ids or slugs, or a template naming one (${steps.<collect>.output.ids}); at most 200. `mode` preview (the
    default) answers one row per picture (the title from the picture's name, the values that would be set) and changes
    nothing; create makes them as the template's status (Inbox), each with the picture in the template's asset field and
    attached with its role. A picture an entry of this type already has fills that entry instead (empty values only,
    unless `replace`). A create needs `confirm_total`, the preview step's todo (${steps.<id>.output.todo}): when there is
    no longer that much to do, it fails and makes nothing. No entry_created per entry; one entry_template_applied."""

    kind: Literal["create_entries_from_template"]
    entry_type: str
    template: str
    assets: list | str
    mode: Literal["preview", "create"] = "preview"
    replace: bool = False
    confirm_total: int | str | None = None
    id: str | None = None

    @model_validator(mode="after")
    def _confirmed(self):
        if self.mode != "preview" and self.confirm_total in (None, ""):
            raise ValueError("a create needs confirm_total: the preview step's todo (${steps.<id>.output.todo})")
        return self


class ApplyTemplateAction(_StepBase):
    """Fills entries with their type's template. Only what is empty unless `replace` (tags and collections
    are added; the status is never changed; approved, published and archived entries are left alone). `entries` is a list
    of entry ids or slugs, or a template naming one; at most 200. `mode` preview (the default) changes nothing; apply
    fills them, and needs `confirm_total`, the preview step's todo. The workflow's author must be an EDITOR or above. No
    entry_updated per entry; one entry_template_applied."""

    kind: Literal["apply_template"]
    entry_type: str
    template: str
    entries: list | str
    mode: Literal["preview", "apply"] = "preview"
    replace: bool = False
    confirm_total: int | str | None = None
    id: str | None = None

    @model_validator(mode="after")
    def _confirmed(self):
        if self.mode != "preview" and self.confirm_total in (None, ""):
            raise ValueError("an apply needs confirm_total: the preview step's todo (${steps.<id>.output.todo})")
        return self


class ApplyPicturePresetAction(_StepBase):
    """Treats pictures with an entry type's picture preset. The preset (or a `template`'s) crops, sizes, grades and converts
    in one pass. `assets` treats those pictures; `entries` treats each entry's picture and puts the treated one in
    its place (the template's treated role, featured by default, and its asset field). A list of ids or slugs, or a
    template naming one (${steps.<collect>.output.ids}); at most 200. `mode` preview (the default) changes nothing; apply
    makes them here, needs `confirm_total` (the preview's todo) and outputs `treated` (original → treated id) and `ids`.
    Each original makes one new picture kept as its version (reused by a re-run); originals are never changed, and no
    asset_uploaded is sent. Entries need an EDITOR author."""

    kind: Literal["apply_picture_preset"]
    entry_type: str
    preset: str | None = None
    template: str | None = None
    assets: list | str | None = None
    entries: list | str | None = None
    role: str | None = None
    mode: Literal["preview", "apply"] = "preview"
    confirm_total: int | str | None = None
    id: str | None = None

    @model_validator(mode="after")
    def _shape(self):
        if not (self.preset or self.template):
            raise ValueError("name a preset, or a template that has one")
        if bool(self.assets) == bool(self.entries):
            raise ValueError("give assets (pictures to treat) or entries (whose pictures to treat), one of them")
        if self.mode != "preview" and self.confirm_total in (None, ""):
            raise ValueError("an apply needs confirm_total: the preview step's todo (${steps.<id>.output.todo})")
        return self


class AutomationResultAction(_StepBase):
    """Settles a hand-off's result. For work an integration action that declares `hands_off` handed to another system (its results are listed
    under Settings > Automation > Results). `status` is the other system's own word for how it went (a template is fine), turned into
    in flight | succeeded | failed by the connection named in `integration`. The result is found
    by `remote_id` (the run's id on the other side), else it is the newest one still in flight for `entry_id` (default: the
    triggering entry) and `integration`. A report that matches nothing is kept as a new result rather than dropped. Optional
    `target` (what was asked, kept on a new result), `message`, `remote_url` (a link to the run, kept when the result has none) and
    `finished_at` (when it finished; default: now). Output
    `result_id`, `status`, `matched` (remote_id | entry | none) and `created`."""

    kind: Literal["automation_result"]
    status: str
    integration: str | None = None
    remote_id: str | None = None
    entry_id: str | None = None
    target: str | None = None
    message: str | None = None
    remote_url: str | None = None
    finished_at: str | None = None
    id: str | None = None

    @model_validator(mode="after")
    def _shape(self):
        if not self.status.strip():
            raise ValueError("an automation_result step needs a `status` (the other system's word, or a template that gives it)")
        return self


class MetricAction(_StepBase):
    """Records a number as an observation (never a conclusion). `metric` (slug), `value`, optional `variant` / `subject`
    labels, `unit` (what the number counts, up to 16 characters: `cents`, `dollars`, `percent`, `ratio`, `seconds`, `minutes`,
    `hours`, `bytes`, `count` show formatted; left out, a row keeps its unit),
    `window` day | week | month (the run's own, in the workspace zone; `at` = another date) or 2026-10-18 /
    2026-W42 / 2026-10. One per metric+variant+subject+window. `op` record (the default) REPLACES it (a total you
    already have; a rerun can't double-count); `op` add raises it by `value` (default 1, negative counts down) — counting
    things as they happen — once per event delivery, so the same event handled twice adds once. A dry run writes
    nothing. `op` read: `metric` (+ `variant`, `subject`, `window_from`, `window_to`, `limit`) → output
    `rows`, `count`, `total`, `text`."""

    kind: Literal["metric"]
    op: Literal["record", "add", "read"] = "record"
    metric: str
    value: float | str | None = None
    variant: str | None = None
    subject: str | None = None
    unit: str | None = None
    window: str = "day"
    at: str | None = None
    window_from: str | None = None
    window_to: str | None = None
    limit: int = Field(default=50, ge=1, le=250)
    id: str | None = None

    @model_validator(mode="after")
    def _shape(self):
        from marvin.services import metrics

        def literal(text) -> bool:
            return isinstance(text, str) and "${" not in text

        if literal(self.metric):
            try:
                metrics.clean_metric(self.metric)
            except metrics.MetricError as e:
                raise ValueError(str(e)) from e
        if self.op in ("record", "add"):
            blank = self.value is None or (isinstance(self.value, str) and not self.value.strip())
            if blank and self.op == "record":
                raise ValueError("a metric step that records needs a `value` (a number, or a template that gives one)")
            if not blank and isinstance(self.value, str) and literal(self.value):
                try:
                    metrics.clean_value(self.value)
                except metrics.MetricError as e:
                    raise ValueError(str(e)) from e
            if self.window_from or self.window_to or "limit" in self.model_fields_set:
                raise ValueError("window_from, window_to and limit go with op read")
            if literal(self.window) and self.window.strip().lower() not in metrics.GRANULARITIES:
                try:
                    metrics.parse_window(self.window)
                except metrics.MetricError as e:
                    raise ValueError(str(e)) from e
        else:
            if self.value is not None or self.at is not None or "window" in self.model_fields_set:
                raise ValueError("value, window and at go with op record or add; a read takes window_from and window_to")
            for bound in (self.window_from, self.window_to):
                if bound and literal(bound):
                    try:
                        metrics.parse_window(bound)
                    except metrics.MetricError as e:
                        raise ValueError(str(e)) from e
        return self


class WaitAction(_StepBase):
    """Waits, then goes on — the run is kept and resumed later. `for`: a span (30m, 12h, 3d, 2w); or `until`: a date
    or a date and time (e.g. ${entry.data.event_date}, or one every entry has: ${entry.publish_at}, ${entry.expire_at},
    ${entry.published_at}), moved by `offset` (-7d: a week before) and, for a date, at `at`
    (default 09:00) — in the workspace's time zone. A moment already past goes on at once (output late). Output
    waited_until, resumed_at. A year at most; the entry going to the Trash, the workflow switched off or this step
    removed, cancels the wait (an edit elsewhere in the workflow applies when it goes on)."""

    kind: Literal["wait"]
    for_: str | None = Field(default=None, alias="for", pattern=r"^\s*\d{1,4}\s*[mhdwMHDW]\s*$")
    until: str | None = None
    offset: str | None = Field(default=None, pattern=r"^\s*[+-]?\d{1,4}\s*[mhdwMHDW]\s*$")
    at: str | None = Field(default=None, pattern=r"^\s*([01]?\d|2[0-3]):[0-5]\d\s*$")
    id: str | None = None

    @model_validator(mode="after")
    def _for_or_until(self):
        if bool(self.for_) == bool(self.until):
            raise ValueError("a wait step takes `for` (a span, e.g. 3d) or `until` (a date), one of them")
        if self.for_ and (self.offset or self.at):
            raise ValueError("offset and at go with `until`, not `for`")
        return self


# A repeat's inner steps: any step but a wait, an approval or another repeat (a run can't park mid-loop).
RepeatStep = Annotated[
    OperationAction
    | EntryAction
    | EmitEventAction
    | HandlerAction
    | WebhookAction
    | IntegrationAction
    | MediaAction
    | CollectAction
    | FetchAction
    | RequestAction
    | SchemaCheckAction
    | EmailAction
    | AlertAction
    | MetricAction
    | SnapshotAction
    | AutomationResultAction,
    Field(discriminator="kind"),
]
MAX_REPEAT_ITEMS = 25
MAX_REPEAT_STEPS = 5
# Names a repeat's item can't take: they'd hide what a run already reads.
RESERVED_ITEM_NAMES = frozenset({"event", "entry", "asset", "resource", "steps", "previous", "input", "site", "vars", "error", "depth", "each"})


class RepeatAction(_StepBase):
    """Runs its `steps` (1–5) once per item of `for_each` (e.g. ${steps.people.output.rows}): the item is ${<as>.*}
    (as: default item), its place ${each.number}/${each.count}; inner steps read each other's output for that item. No
    wait/approval/repeat inside. limit ≤ 25; on_item_error stop (default) or continue. Output count, done, failed,
    results, errors."""

    kind: Literal["repeat"]
    for_each: str | list
    as_: str = Field(default="item", alias="as", pattern=r"^[a-z][a-z0-9_]{0,30}$")
    steps: list[RepeatStep] = Field(min_length=1, max_length=MAX_REPEAT_STEPS)
    limit: int = Field(default=MAX_REPEAT_ITEMS, ge=1, le=MAX_REPEAT_ITEMS)
    on_item_error: Literal["stop", "continue"] = "stop"
    id: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _no_agent_inside(cls, data: Any) -> Any:
        if isinstance(data, dict):
            _no_agent_step(data.get("steps"), "a repeat step")
        return data

    @field_validator("as_")
    @classmethod
    def _not_reserved(cls, name: str) -> str:
        if name in RESERVED_ITEM_NAMES:
            raise ValueError(f"“{name}” is already something a run reads: name the item something else (person, row, item)")
        return name


# Parallel branches: named lists of steps that run independently, then join. A branch holds plain steps only (the same
# ones a repeat may): a run can't park mid-branch, and nesting stops at one level.
MAX_PARALLEL_BRANCHES = 5
MAX_BRANCH_STEPS = 5
NOT_IN_A_CONTAINER = ("wait", "approval", "repeat", "parallel")
"""The step kinds neither a repeat nor a parallel branch may hold (the union above refuses them; their executors refuse
them too, for a stored definition that skipped it)."""


class ParallelBranch(_DefnBase):
    """One branch of a parallel step: a `name` (read later as ${steps.<id>.output.branches.<name>.*}) and its `steps`
    (1–5)."""

    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,30}$")
    steps: list[RepeatStep] = Field(min_length=1, max_length=MAX_BRANCH_STEPS)

    @model_validator(mode="before")
    @classmethod
    def _plain_steps_only(cls, data: Any) -> Any:
        steps = data.get("steps") if isinstance(data, dict) else None
        _no_agent_step(steps, "a parallel step's branches")
        held = sorted({str(s.get("kind")) for s in steps if isinstance(s, dict)} & set(NOT_IN_A_CONTAINER)) if isinstance(steps, list) else []
        if held:
            raise ValueError(
                f"a branch can't hold a {', '.join(held)} step: a run can't wait, or nest, in the middle of branches. "
                "Put the wait or approval before the parallel step or after it"
            )
        return data


class ParallelAction(_StepBase):
    """Runs 2–5 named `branches` (1–5 steps each) in order; a branch reads what ran before, not its siblings. `join`:
    all (default) or any (the first branch to succeed wins, the rest are skipped). `on_branch_failure`: fail (default:
    fails the step when the join isn't met) or continue (never fails the step: read `satisfied`, `text`). Output
    `branches.<name>` {status, error, steps, output}. No wait/approval/repeat inside."""

    kind: Literal["parallel"]
    branches: list[ParallelBranch] = Field(min_length=2, max_length=MAX_PARALLEL_BRANCHES)
    join: Literal["all", "any"] = "all"
    on_branch_failure: Literal["fail", "continue"] = "fail"
    id: str | None = None

    @model_validator(mode="after")
    def _names_differ(self):
        names = [b.name for b in self.branches]
        if len(set(names)) != len(names):
            raise ValueError("each branch needs its own name")
        return self


ACTION_MODELS: dict[str, type[_DefnBase]] = {
    "operation": OperationAction,
    "entry": EntryAction,
    "emit_event": EmitEventAction,
    "handler": HandlerAction,
    "webhook": WebhookAction,
    "integration": IntegrationAction,
    "approval": ApprovalAction,
    "agent": AgentAction,
    "media": MediaAction,
    "collect": CollectAction,
    "fetch": FetchAction,
    "request": RequestAction,
    "schema_check": SchemaCheckAction,
    "email": EmailAction,
    "alert": AlertAction,
    "metric": MetricAction,
    "snapshot": SnapshotAction,
    "record": RecordAction,
    "delete_entries": DeleteEntriesAction,
    "create_entries_from_template": CreateEntriesFromTemplateAction,
    "apply_template": ApplyTemplateAction,
    "apply_picture_preset": ApplyPicturePresetAction,
    "automation_result": AutomationResultAction,
    "wait": WaitAction,
    "repeat": RepeatAction,
    "parallel": ParallelAction,
}

Action = Annotated[
    OperationAction
    | EntryAction
    | EmitEventAction
    | HandlerAction
    | WebhookAction
    | IntegrationAction
    | ApprovalAction
    | AgentAction
    | MediaAction
    | CollectAction
    | FetchAction
    | RequestAction
    | SchemaCheckAction
    | EmailAction
    | AlertAction
    | MetricAction
    | SnapshotAction
    | RecordAction
    | DeleteEntriesAction
    | CreateEntriesFromTemplateAction
    | ApplyTemplateAction
    | ApplyPicturePresetAction
    | AutomationResultAction
    | WaitAction
    | RepeatAction
    | ParallelAction,
    Field(discriminator="kind"),
]


# ── Conditions (recursive: a leaf {field, op, value} OR a group {all|any|not}) ─
class Condition(_DefnBase):
    """A leaf `{field, op, value}`, or a group `{all: [...]}` / `{any: [...]}` / `{not: {...}}`."""

    # Leaf:
    field: str | None = None
    op: str | None = None
    value: Any = None
    # Group (nestable; `not` is a Python keyword → aliased):
    all: list[Condition] | None = None
    any: list[Condition] | None = None
    not_: Condition | None = Field(default=None, alias="not")


# ── Target selector (the "FROM" clause) ───────────────────────────────────────
class Target(_DefnBase):
    """Run on a query of entries, assets or resources instead of the trigger's one item: each match runs the steps
    as `entry`, `asset` or `resource` (`query`: that entity's keys, see the authoring guide's target section)."""

    entity: Literal["entry", "asset", "resource"] = "entry"
    query: dict[str, Any] = Field(default_factory=dict)


# ── The whole definition ──────────────────────────────────────────────────────
class AutomationDefinition(_DefnBase):
    trigger: Trigger | None = None
    target: Target | None = None
    # A top-level list is an implicit AND; a single group dict is also accepted (JSON-mode advanced).
    conditions: list[Condition] | Condition | None = None
    actions: list[Action] = Field(default_factory=list)
    # Steps run when a step of `actions` fails, in the same run and on the same entry, with the failure
    # as `${error.*}` (message, code, step, kind, at). The run still counts as failed.
    on_failure: list[Action] | None = None
    # How a failing integration step is handled. "policy" (the default) applies the integration's own
    # error policy — send the entry to review, retry later, alert admins, or carry on. "fail" opts this
    # workflow out: its integration steps fail as plain failures (the connection's admin alert still
    # fires). A workflow with on_failure steps runs those instead of the policy either way.
    integration_errors: Literal["policy", "fail"] | None = None

    @field_validator("on_failure")
    @classmethod
    def _no_waiting_on_failure(cls, steps):
        if steps and any(getattr(s, "kind", None) == "approval" for s in steps):
            raise ValueError("an approval step can't run in on_failure: the failed run ends there")
        return steps

    @model_validator(mode="before")
    @classmethod
    def _default_trigger_type(cls, data: Any) -> Any:
        """A trigger without an explicit ``type`` means "event" (the engine's default). The
        discriminated union needs the tag present, so fill it in before validation."""
        if isinstance(data, dict):
            trig = data.get("trigger")
            if isinstance(trig, dict) and "type" not in trig:
                data = {**data, "trigger": {**trig, "type": "event"}}
        return data


Condition.model_rebuild()
for _step_model in ACTION_MODELS.values():
    _step_model.model_rebuild()


def definition_json_schema() -> dict:
    """The definition's JSON Schema — advertised by /api/automations/options so the builder + SDK
    mirror one declaration instead of hand-maintaining a parallel shape."""
    return AutomationDefinition.model_json_schema(by_alias=True)
