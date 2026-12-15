"""Pydantic schemas for workspace automations (Flavor B: event → conditions → actions).

The `definition` is intentionally a loose dict at the API boundary — the automation engine
validates/executes it. `AutomationOptions` advertises the builder's vocabulary (trigger events,
condition operators, action kinds) so the UI is backend-driven rather than hardcoding it.
"""

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import UUID4, ConfigDict, Field

from marvin.schemas._marvin import _MarvinModel
from marvin.schemas.group.social_inbox import CaptionCheckResult
from marvin.schemas.platform.entry_templates import EntryTemplateResult


class AutomationCreate(_MarvinModel):
    name: str
    slug: str | None = None  # generated from name when omitted
    enabled: bool = False
    definition: dict = {}  # {trigger, conditions, actions} — validated by the engine
    source_recipe: str | None = None  # the Workflow Library recipe it was made from (its id); recorded, with its version

    model_config = ConfigDict(from_attributes=True)


class AutomationUpdate(_MarvinModel):
    name: str | None = None
    enabled: bool | None = None
    definition: dict | None = None

    model_config = ConfigDict(from_attributes=True)


class AutomationRunRequest(_MarvinModel):
    """A run's inputs, by name — the workflow's manual trigger declares them (`trigger.inputs`)."""

    inputs: dict[str, Any] | None = None


class AutomationRead(_MarvinModel):
    id: UUID4
    group_id: UUID4
    name: str
    slug: str
    enabled: bool
    definition: dict = {}
    created_by: UUID4 | None = None
    source_integration_id: UUID4 | None = None
    """Read-only "installed by": the integration whose blueprint created this (null: made by a person)."""
    source_blueprint: str | None = None
    """Read-only: the slug of the blueprint that created this, if one did."""
    source_package: str | None = None
    """Read-only: the slug of the package it belongs to, if any (the Workflows page groups and collapses by it)."""
    source_recipe: str | None = None
    """Read-only: the Workflow Library recipe it was made from, if it was."""
    source_recipe_version: str | None = None
    """Read-only: that recipe's version when it was made (the Library says when the recipe has changed since)."""
    edited_since_install: bool = False
    """Read-only: an integration's workflow whose steps were changed in this workspace since it was installed."""
    last_run_at: datetime | None = None
    """Read-only, on the list only: when its newest run started (null: it has never run)."""
    last_run_status: str | None = None
    """Read-only, on the list only: how that run went (running | success | partial | failed | cancelled; null: never run)."""
    failed_runs_7d: int = 0
    """Read-only, on the list only: how many of its runs failed (failed or partial) in the last 7 days — the dashboard's count."""
    attention: str | None = None
    """Read-only, on the list only: why it needs a look (last_run_failed | off_while_integration_on; null: it doesn't). A failure an
    integration's error policy handled doesn't count."""

    model_config = ConfigDict(from_attributes=True)


class AutomationAttention(_MarvinModel):
    """What in Automation needs a look: a count per kind of item, and where to go first."""

    total: int = 0
    kinds: dict[str, int] = {}
    first_page: str | None = None
    """The list page (filtered to Needs attention) of the first kind with something flagged; null when nothing is."""


class AutomationActionOption(_MarvinModel):
    """One operation the builder can offer as an `operation` action."""

    op: str
    name: str
    description: str
    entity_types: list[str] = []
    writes_back: bool = False  # whether this op has a write-back map (offer the toggle)

    model_config = ConfigDict(from_attributes=True)


class AutomationWebhookOption(_MarvinModel):
    """One of the workspace's configured webhooks, offered to the `webhook` action."""

    id: UUID4
    name: str
    url: str
    method: str = "POST"

    model_config = ConfigDict(from_attributes=True)


class AutomationTargetOption(_MarvinModel):
    """Another automation in the workspace — a chained/on-error trigger may target it."""

    id: UUID4
    slug: str
    name: str

    model_config = ConfigDict(from_attributes=True)


class AutomationIncomingWebhookOption(_MarvinModel):
    """One of the workspace's incoming webhooks — an `incoming_webhook` trigger targets it by slug."""

    id: UUID4
    slug: str
    name: str
    enabled: bool = False
    has_token: bool = False  # whether a token has been minted (the endpoint is live)

    model_config = ConfigDict(from_attributes=True)


class AutomationAgentOption(_MarvinModel):
    """A persona agent an agent step may name. `can_draft`: its permissions let it save drafts on its own, for the person
    asking (Entries: author set to Allow) — what the step needs it to do."""

    slug: str
    name: str
    description: str | None = None
    enabled: bool = True
    can_draft: bool = False

    model_config = ConfigDict(from_attributes=True)


class AutomationPlaybookOption(_MarvinModel):
    """A published Playbook an agent step may add to its run."""

    name: str
    description: str | None = None
    manual_only: bool = False

    model_config = ConfigDict(from_attributes=True)


class AutomationConditionField(_MarvinModel):
    """A field a condition can reference, suggested per trigger context (guided builder)."""

    field: str  # dotted path, e.g. "entry.entry_type" or "event.payload."
    label: str
    description: str = ""

    model_config = ConfigDict(from_attributes=True)


class AutomationOptions(_MarvinModel):
    """The builder's vocabulary — so the UI doesn't hardcode triggers/ops/operators."""

    trigger_types: list[str] = []  # event | manual (schedule/webhook/chat/mcp/… as they land)
    triggers: list[str] = []  # event names, for trigger_type="event" (flat, all groups)
    trigger_groups: dict[str, list[str]] = {}  # same event names grouped (Entries/Assets/…) for the picker
    emittable: list[str] = []  # event names the emit_event step offers (the event catalog's `emittable`)
    condition_ops: list[str] = []  # eq | neq | contains | exists
    # Suggested condition fields per trigger type — so the builder offers the right fields and can't
    # silently pair an entry.* condition with a trigger that has no entry.
    condition_fields: dict[str, list[AutomationConditionField]] = {}
    action_kinds: list[str] = []  # operation / emit_event / handler / webhook
    handlers: list[str] = []  # task names the `handler` action may run (the backend allowlist), for its name picker
    operations: list[AutomationActionOption] = []
    webhooks: list[AutomationWebhookOption] = []  # the workspace's configured (outgoing) webhooks
    automations: list[AutomationTargetOption] = []  # other automations (chained/on-error targets)
    incoming_webhooks: list[AutomationIncomingWebhookOption] = []  # ingress webhooks (incoming_webhook trigger)
    agents: list[AutomationAgentOption] = []  # persona agents the agent step may name
    playbooks: list[AutomationPlaybookOption] = []  # published Playbooks the agent step may add
    # JSON Schema of the definition (trigger/action/condition/target discriminated unions) — the one
    # structural declaration the builder + SDK mirror. dict-typed to pass the schema through verbatim.
    definition_schema: dict = {}

    model_config = ConfigDict(from_attributes=True)


class AutomationValidationIssue(_MarvinModel):
    """One advisory coherence issue in a definition (not a hard error)."""

    level: str  # "warning" | "error"
    message: str
    where: str  # "trigger" | "condition" | "action"
    index: int | None = None  # position within conditions/actions, when applicable
    path: str | None = None  # the key the issue is about, as an author reads it (actions[0].op), when known

    model_config = ConfigDict(from_attributes=True)


class AutomationValidateRequest(_MarvinModel):
    definition: dict = {}

    model_config = ConfigDict(from_attributes=True)


class AutomationValidateResult(_MarvinModel):
    issues: list[AutomationValidationIssue] = []

    model_config = ConfigDict(from_attributes=True)


class AutomationPreviewMatch(_MarvinModel):
    """One entity a `target` selector resolved to (dry-run preview): an entry (entry_type, status, title) or an
    asset / resource (name, asset_type / resource_type, trashed)."""

    id: str
    entity: str = "entry"
    entry_type: str | None = None
    status: str | None = None
    title: str | None = None
    slug: str | None = None
    name: str | None = None
    asset_type: str | None = None
    resource_type: str | None = None
    trashed: bool | None = None

    model_config = ConfigDict(from_attributes=True)


class AutomationPreviewRequest(_MarvinModel):
    definition: dict = {}
    payload: dict = {}  # simulates $event.payload for the query/conditions

    model_config = ConfigDict(from_attributes=True)


class AutomationPreviewResult(_MarvinModel):
    """Dry-run of a `target` selector — which entities it resolves to, before running anything."""

    has_target: bool = False  # false when the definition has no target selector
    entity: str = "entry"
    total: int = 0  # entities matching the query (the FROM count, pre-cap)
    capped: bool = False  # total exceeded the run cap (only the first N would run)
    matches: list[AutomationPreviewMatch] = []  # capped set that also passes conditions (the WHERE)
    error: str | None = None

    model_config = ConfigDict(from_attributes=True)


class AutomationActionExecutionRead(_MarvinModel):
    """One recorded step within a run — which target, which action, and how it went."""

    id: UUID4
    target_index: int = 0
    target_entity_type: str | None = None
    target_entity_id: str | None = None
    action_index: int = 0
    kind: str
    label: str | None = None
    status: str
    error: str | None = None
    duration_ms: int | None = None
    output_snapshot: dict | None = None
    handling: dict | None = None
    """How the integration's error policy handled this failed step: {code, applied, summary, retry?}."""

    model_config = ConfigDict(from_attributes=True)


class AutomationExecutionRead(_MarvinModel):
    """One recorded run of an automation (compact — for the history list)."""

    id: UUID4
    automation_id: UUID4 | None = None
    automation_slug: str
    trigger_type: str
    status: str
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration_ms: int | None = None
    targets_matched: int = 1
    targets_run: int = 0
    capped: bool = False
    steps_total: int = 0
    steps_ok: int = 0
    steps_failed: int = 0
    error: str | None = None
    correlation_id: str | None = None
    triggered_by: UUID4 | None = None
    handled: bool = False
    """A failed run whose every failure an integration's error policy took in hand (review, retry, …)."""
    retry_of_id: UUID4 | None = None
    """On a retry run: the run whose failed step it resumed."""

    model_config = ConfigDict(from_attributes=True)


class ExecutionRetryRead(_MarvinModel):
    """A failed integration step's retry chain — pending, parked (waiting for the connection), or done."""

    id: UUID4
    status: str
    integration_slug: str
    action: str
    code: str
    step_index: int
    entry_id: UUID4 | None = None
    attempt: int = 0
    max_attempts: int = 0
    next_attempt_at: datetime | None = None
    finished_at: datetime | None = None
    last_error: str | None = None
    origin_execution_id: UUID4 | None = None

    model_config = ConfigDict(from_attributes=True)


class AutomationExecutionDetail(AutomationExecutionRead):
    """A run plus its per-step records and the definition it ran against."""

    definition_snapshot: dict | None = None
    actions: list[AutomationActionExecutionRead] = []
    retry_chain: list[AutomationExecutionRead] = []
    """The original run and each retry of it, oldest first — just this run when it has none."""
    retries: list[ExecutionRetryRead] = []
    """The retry chains its failures started (what happens next, or how it ended)."""

    model_config = ConfigDict(from_attributes=True)


# ── Workflow Library (services/automation/recipes) ─────────────────────────────
class WorkflowRecipeVariable(_MarvinModel):
    """A setup placeholder the person fills: its `type` says which picker (entry_type_slug, field_key, webhook_id…)."""

    name: str
    type: str
    description: str = ""
    example: Any = None
    optional: bool = False  # may be left blank (a list then stays empty)


class WorkflowRecipeTrigger(_MarvinModel):
    type: str  # event | manual | schedule | subscription | incoming_webhook | on_error
    event: str | None = None
    note: str | None = None


class WorkflowRecipeSideEffect(_MarvinModel):
    kind: str  # content_mutation | external_post | paid_call | notification | email
    description: str = ""


class WorkflowRecipeSupportingObject(_MarvinModel):
    """Something set up alongside the recipe — for a configuration recipe, the whole of it."""

    kind: str  # email_event_subscription | notification_settings | outgoing_webhook | integration_connection | …
    name: str = ""
    purpose: str = ""
    required: bool = False


class WorkflowRecipeDependency(_MarvinModel):
    """An idea's gap: the capability it waits on (a key of `WorkflowLibraryRead.capabilities`) and why."""

    capability: str
    why: str = ""


class WorkflowRecipeUse(_MarvinModel):
    """A workflow in this workspace made from a recipe."""

    id: UUID4
    name: str
    slug: str
    enabled: bool
    outdated: bool = False  # the recipe has changed since this workflow was made from it


class WorkflowRecipeSource(_MarvinModel):
    """Where a recipe came from when an installed integration ships it (absent for Marvin's own)."""

    provider: str
    name: str
    package: str | None = None
    version: str | None = None


class WorkflowRecipe(_MarvinModel):
    """One catalogue entry, and whether this workspace can use it: `missing` empty → ready here."""

    id: str
    title: str
    outcome: str
    category: str
    category_slug: str
    tags: list[str] = []
    trigger: WorkflowRecipeTrigger
    status: str  # verified-current | supported-after-configuration | needs-engine-capability | needs-adapter
    shape: str  # workflow | configuration | idea
    providers: list[str] = []  # integration providers it needs connected
    capabilities: list[str] = []  # …or what a connected integration must be able to do (notify), whichever provider
    in_use: list[WorkflowRecipeUse] = []  # this workspace's workflows made from it
    side_effects: list[WorkflowRecipeSideEffect] = []
    setup_variables: list[WorkflowRecipeVariable] = []
    supporting_objects: list[WorkflowRecipeSupportingObject] = []
    dependencies: list[WorkflowRecipeDependency] = []
    missing: list[str] = []
    source: WorkflowRecipeSource | None = None  # an integration's recipe: which plugin ships it


class WorkflowCapability(_MarvinModel):
    name: str
    priority: str = ""
    acceptance: str = ""


class WorkflowLibraryEntryType(_MarvinModel):
    slug: str
    name: str
    fields: list[str] = []
    date_fields: list[str] = []  # those of `fields` that hold a date or a date and time


class WorkflowLibraryIntegration(_MarvinModel):
    slug: str
    name: str
    provider: str
    enabled: bool = False
    capabilities: list[str] = []  # what it can do for a step naming a capability (notify)


class WorkflowLibraryRef(_MarvinModel):
    """A collection, an outgoing webhook (`id`) or an incoming one (`slug`) — what a picker offers."""

    id: str | None = None
    slug: str | None = None
    name: str
    enabled: bool | None = None


class WorkflowLibraryRefs(_MarvinModel):
    """The workspace's names every setup picker draws from, in one fetch."""

    entry_types: list[WorkflowLibraryEntryType] = []
    integrations: list[WorkflowLibraryIntegration] = []
    collections: list[WorkflowLibraryRef] = []
    outgoing_webhooks: list[WorkflowLibraryRef] = []
    incoming_webhooks: list[WorkflowLibraryRef] = []
    statuses: list[str] = []
    agents: list[WorkflowLibraryRef] = []  # the persona agents an agent recipe may name (slug, name)


class WorkflowLibraryRead(_MarvinModel):
    recipes: list[WorkflowRecipe] = []
    capabilities: dict[str, WorkflowCapability] = {}
    refs: WorkflowLibraryRefs = WorkflowLibraryRefs()


class RecipeConfigureRequest(_MarvinModel):
    vars: dict[str, Any] = {}


class RecipeConfigureResult(_MarvinModel):
    """A recipe filled in for this workspace — not saved. `issues` are what the builder would flag (shown, not blocking)."""

    name: str
    definition: dict
    issues: list[AutomationValidationIssue] = []


# ── Approval steps (services/automation/approvals.py) ──────────────────────────
class ApprovalPostPreview(_MarvinModel):
    """What the step after an approval will post (a ``social.post`` step), interpolated as the approved run will, and each
    network's caption check (services/integrations/caption_check.py)."""

    text: str
    results: list[CaptionCheckResult] = Field(default_factory=list)


class WorkflowApprovalField(_MarvinModel):
    """A box the approver may change before approving (an approval step's `fields`), with the text it was asked with."""

    name: str
    label: str
    type: str = "textarea"  # text | textarea
    value: str = ""  # the text as asked: what the steps after it use unless it is changed
    max_length: int
    required: bool = True
    carried: bool = False  # it starts from the text a Redo with changes left, not from the step's own


class ApprovalEstimateItem(_MarvinModel):
    """One paid step's likely cost, from this workspace's own earlier calls like it (services/integrations/estimate.py)."""

    step: str | None = None  # the step's id
    text: str  # "About 120 ElevenLabs credits (for 4 seconds, going by the last 6 like it)", or "…: cost unknown (…)"
    amount: float | None = None
    unit: str | None = None  # "<provider> credits" | "USD"
    calls: int | None = None  # how many earlier calls it went by
    unknown: bool = False
    guess: bool = False  # the provider's own placeholder figure (nothing here measured yet): the text says so


class ApprovalEstimateTotal(_MarvinModel):
    amount: float
    unit: str
    guess: bool = False  # one of the lines it adds up is a guess


class ApprovalEstimate(_MarvinModel):
    """What the paid steps an approval guards are likely to cost: one line (`text`), each step's, and a `total` when they add up."""

    text: str
    items: list[ApprovalEstimateItem] = Field(default_factory=list)
    total: ApprovalEstimateTotal | None = None


class ApprovalSpendLimit(_MarvinModel):
    """The workspace's daily limit on paid approvals (Settings → General → Workflows) and how much of it is used today (UTC)."""

    limit: int
    used_today: int
    resets_at: str  # midnight UTC


class WorkflowApprovalRead(_MarvinModel):
    """A workflow run waiting at an Approval step (or the decision on one)."""

    id: UUID4
    automation_id: UUID4
    automation_name: str | None = None
    automation_slug: str | None = None
    execution_id: UUID4 | None = None  # the run that asked (GET /automations/runs/{execution_id} says where it stands)
    message: str
    detail: str | None = None  # the long part of the question (a whole prompt), to show folded under the message
    approvers: str  # editor | admin — who may decide
    status: str  # pending | approved | denied | expired | stale
    entry_id: UUID4 | None = None
    entry_title: str | None = None
    created_at: datetime | None = None
    expires_at: datetime
    decided_by: UUID4 | None = None
    decided_by_name: str | None = None  # who decided, as a name to read
    decided_at: datetime | None = None
    note: str | None = None
    choices: list[str] | None = None  # an approval with choices: the labels to pick from
    choice: str | None = None  # the one picked, once approved
    image_url: str | None = None  # a picture shown with the question
    post_preview: ApprovalPostPreview | None = None  # pending, and the next step posts: what it will post, checked per network
    fields: list[WorkflowApprovalField] | None = None  # boxes to change before approving (a prompt), as asked
    field_values: dict[str, str] | None = None  # once approved: the boxes' text as approved
    edited_fields: list[str] = Field(default_factory=list)  # once approved: the boxes changed
    redo: str | None = None  # the choice that makes it again: picked with a changed box, the next try starts from it
    paid: bool = False  # it guards a paid step: what the daily limit on paid approvals counts
    spend_limit: ApprovalSpendLimit | None = None  # pending and paid, with a limit set: how much of today's is used
    estimate: ApprovalEstimate | None = None  # pending, and it guards a paid step: what that is likely to cost (or "cost unknown")


class WorkflowRunWaitingOn(_MarvinModel):
    """An approval a run waits on. `message` is null for a reader below the step's `approvers` (it is not theirs to read)."""

    approval_id: UUID4
    message: str | None = None
    approvers: str  # editor | admin


class WorkflowRunJob(_MarvinModel):
    """The worker job a run's last step started (an entry with a `kind` and a worker `status`), as it stands now."""

    entry_id: UUID4
    slug: str
    kind: str
    status: str  # queued | claimed | running | done | failed
    finished: bool


class WorkflowRunState(_MarvinModel):
    """Where a run stands, followed past its approvals and waits to the runs that went on from it
    (services/automation/run_state.py). No step outputs and no log: the run's detail is the admin's Runs page."""

    execution_id: UUID4
    automation_slug: str
    automation_name: str | None = None  # null: the workflow has been deleted since
    state: Literal["starting", "running", "waiting", "working", "done", "failed", "cancelled"]
    """starting: recorded, no step has run yet. running. waiting: on a person (`waiting_on`). working: the run ended
    and the worker job it started has not. done. failed (`error`). cancelled: it will not go on (its wait was
    cancelled, or its workflow was switched off while it was parked)."""
    started_at: datetime | None = None
    finished_at: datetime | None = None  # set once the state is done, failed or cancelled
    error: str | None = None
    steps_total: int = 0  # the workflow's steps (per entry, for a run over several)
    steps_ok: int = 0  # steps finished so far, across the run and the runs that went on from it
    steps_failed: int = 0
    waiting_on: list[WorkflowRunWaitingOn] = Field(default_factory=list)
    continued_by: UUID4 | None = None  # the newest run that went on from this one after an approval or a wait
    job: WorkflowRunJob | None = None


class WorkflowState(_MarvinModel):
    """One workflow by slug, for a page that offers to run it: is it there, is it on, and may the caller run it."""

    found: bool
    id: UUID4 | None = None  # what `POST /automations/{id}/run` takes
    enabled: bool = False
    name: str | None = None
    can_run: bool = False


class SelectionCondition(_MarvinModel):
    """One condition of a reason something is left out, as a `collect` query's `where` item."""

    field: str = Field(min_length=1, max_length=80)
    op: Literal["eq", "neq", "in", "contains", "exists", "missing", "gt", "gte", "lt", "lte"]
    value: Any = None


class WorkflowSelectionRequest(_MarvinModel):
    slug: str = Field(min_length=1, max_length=80)
    inputs: dict[str, Any] = Field(default_factory=dict)
    """The run's inputs, as `POST /{id}/run` takes them."""
    left_out: list[Annotated[list[SelectionCondition], Field(min_length=1, max_length=4)]] = Field(default_factory=list, max_length=4)
    """Reasons an entry is not in the list, each a `where` (1 to 4 conditions) counted in place of the collect's own."""


class WorkflowSelection(_MarvinModel):
    """What a manual workflow would act on if it ran now: the entries its first step, a `collect`, gathers
    (services/automation/selection.py), or, when it starts by previewing a template, that preview. `found` false: the
    workflow starts with neither (or is not here)."""

    found: bool
    step: str | None = None  # the collect step's id
    ids: list[str] = Field(default_factory=list)
    """The entries it would gather, in its order: at most `limit`."""
    count: int = 0
    total: int = 0  # every entry that matches, before `limit`: more than `count` means "the next `count` of `total`"
    limit: int | None = None
    left_out: list[int] = Field(default_factory=list)
    """For each reason asked, how many entries of the same query match it instead (they may overlap)."""
    preview: EntryTemplateResult | None = None
    """A workflow that starts with a template's preview step (`create_entries_from_template` or `apply_template`): what that
    step answers, one row per picture or entry with its title, the values it would set and its picture. `count` is its
    `todo`; there are no `ids` and nothing is counted as left out."""


class WorkflowApprovalManyItem(_MarvinModel):
    id: UUID4
    choice: str | int | None = None  # an approval with choices: the one to approve it with
    fields: dict[str, str] | None = Field(default=None, max_length=8)  # its own boxes, changed (as on one decide)


class WorkflowApprovalDecideMany(_MarvinModel):
    """Several waiting approvals answered at once ("Approve all 20"), each with its own choice and boxes."""

    decision: Literal["approve", "deny"]
    note: str | None = None
    items: list[WorkflowApprovalManyItem] = Field(min_length=1, max_length=50)


class WorkflowApprovalManyResult(_MarvinModel):
    id: str
    status: str | None = None  # approved | denied | stale, as decided
    error: str | None = None  # why this one was not taken (already decided, a box refused); the others still went
    code: int | None = None


class WorkflowApprovalDecision(_MarvinModel):
    decision: Literal["approve", "deny"]
    note: str | None = None
    choice: str | int | None = None  # an approval with choices: the label (or its index) to approve with
    fields: dict[str, str] | None = Field(default=None, max_length=8)
    """An approval with boxes (`fields` on the card): {name: text} to approve with; a box left out, or unchanged, keeps
    the text it was asked with. Ignored on a deny."""
