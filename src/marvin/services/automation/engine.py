"""Run a workspace's Flavor B automations for one event.

The listener normalizes an :class:`Event` into a small ``event_ctx`` dict and calls
:func:`run_automations_for_event`. The engine loads the group's enabled automations, builds the
match context (event + the referenced entry), evaluates trigger + conditions, and runs each matching
automation's action pipeline in order — threading ``$previous`` between steps.

Actions dispatch through the action-executor registry (`actions.run_action`) — one executor per
`kind` (operation/emit_event/handler/webhook). The dispatcher is injected (default = the registry) so
the engine is unit-testable without real executors.
"""

import uuid
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic, sleep
from typing import Any
from uuid import uuid4

from marvin.core.root_logger import get_logger
from marvin.services.event_bus_service.correlation import correlation_scope, current_correlation_id, workflows_running

from .actions import AutomationActionError, IntegrationStepError
from .actions import run_action as _registry_run_action
from .actions.approval import PARK
from .authz import resolve_authorizer_role
from .matcher import explain, matches
from .recorder import CollectingRecorder, NullRecorder
from .summary import collapse, failed_step, handlings, run_handled, run_message, step_summary, trigger_ref

_log = get_logger(__name__)

MAX_ACTIONS = 10  # per-automation guardrail against a runaway pipeline
MAX_ACTIONS_CAP = 25  # the most a workspace may raise it to (Settings → General → Workflows)
DEFAULT_APPROVAL_HOURS = 72


def _prefs_value(session, group_id, column: str):
    from marvin.db.models.groups.preferences import GroupPreferencesModel

    if session is None or group_id is None:
        return None
    return session.query(getattr(GroupPreferencesModel, column)).filter(GroupPreferencesModel.group_id == group_id).scalar()


def _whole(value) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def workflow_max_steps(session, group_id) -> int:
    """Steps a workflow runs before it stops in this workspace: its own setting (clamped to 1-25), else MAX_ACTIONS."""
    value = _whole(_prefs_value(session, group_id, "workflow_max_steps"))
    return max(1, min(value, MAX_ACTIONS_CAP)) if value else MAX_ACTIONS


def approval_default_hours(session, group_id) -> int:
    """Hours an approval waits when its step sets none: the workspace's setting (clamped to 1-720), else 72."""
    value = _whole(_prefs_value(session, group_id, "approval_expires_hours"))
    return max(1, min(value, 720)) if value else DEFAULT_APPROVAL_HOURS


MAX_REACTION_DEPTH = 3  # how many automation/emit_event hops a single chain may span before we stop

# The automations whose runs are on the current call stack: one reaction chain. What a run does — an
# entry step's entry_updated, an emit_event, its own automation_ran — is dispatched synchronously inside
# it, so an automation that finds its own id here would be reacting to its own work (or to a reaction
# to it): it sits that event out. Other automations react as usual, and a later, independent event
# (dispatched outside the run) triggers it again.
_running = workflows_running


def _run_key(automation) -> str:
    return str(getattr(automation, "id", None) or getattr(automation, "slug", ""))


def _step_integration_slug(action: dict, context: dict) -> str | None:
    """The slug an integration step acted on: its own `integration`, or what a templated one (`${event.integration}`) came out as."""
    slug = action.get("integration")
    if isinstance(slug, str) and "${" in slug:
        from .matcher import interpolate

        return str(interpolate(slug, context) or "") or None
    return slug


def _own_chain_workflows(event_ctx) -> set[str]:
    """The workflows an operational event (a failed webhook delivery, a budget crossing, a connection needing
    attention, a failed scheduled task) must not wake because their own work caused it. Normally that is the `_running`
    guard: what a run does is dispatched inside it. This covers the cause that runs after the run — a webhook
    delivery of an event the workflow sent — whose failure is announced with the workflows that sent that event
    (`caused_by_workflows`, read when it was dispatched). The event says who caused it; nothing is looked up, so the
    answer can't depend on which run has been recorded yet, or on which other workflows happened to run first in the
    chain. A failure nobody's workflow caused names none and wakes every workflow that answers it."""
    from marvin.services.events.event_catalog import OPERATIONAL_EVENT_TYPES

    if event_ctx.get("event_type") not in OPERATIONAL_EVENT_TYPES:
        return set()
    return {str(key) for key in event_ctx.get("caused_by_workflows") or ()}


@contextmanager
def _running_scope(automation):
    token = _running.set(_running.get() | {_run_key(automation)})
    try:
        yield
    finally:
        _running.reset(token)


# One workflow running on one entry at a time (db/models/groups/workflow_entry_locks.py).
TURN_LEASE_SECONDS = 300  # longest a run holds an entry before another may take it over (a crashed worker)
TURN_WAIT_SECONDS = 120  # longest a run waits for its turn; then it goes ahead and says so in the log
TURN_POLL_SECONDS = 0.5


def _take_turn(session, automation_id, entry_id, holder: str) -> bool:
    """Hold the (workflow, entry) turn if it is free or its lease ran out. Commits."""
    from datetime import timedelta

    from sqlalchemy import update

    from marvin.db.models.groups.workflow_entry_locks import WorkflowEntryLockModel as Lock

    now = datetime.now(UTC)
    lease = now + timedelta(seconds=TURN_LEASE_SECONDS)
    mine = (Lock.automation_id == automation_id) & (Lock.entry_id == entry_id)
    expired = session.execute(update(Lock).where(mine, Lock.lease_until < now).values(holder=holder, lease_until=lease)).rowcount
    if not expired:
        dialect = session.get_bind().dialect.name
        if dialect == "postgresql":
            from sqlalchemy.dialects.postgresql import insert
        else:
            from sqlalchemy.dialects.sqlite import insert
        row = {"id": uuid4(), "automation_id": automation_id, "entry_id": entry_id, "holder": holder, "lease_until": lease}
        claim = insert(Lock).values(**row, created_at=now, update_at=now).on_conflict_do_nothing(index_elements=["automation_id", "entry_id"])
        expired = session.execute(claim).rowcount
    session.commit()
    return bool(expired)


@contextmanager
def _entry_turn(session, automation, entry_id, *, dry_run: bool = False, logger=None):
    """Run this workflow on this entry only when no other run of it is — a retry and a fresh run, or the same event
    handled twice, would both act on the entry as they first read it. Yields whether it had to wait: then the caller
    reads the entry again (the other run may have changed it, or made what this one was about to make)."""
    automation_id = getattr(automation, "id", None)
    if dry_run or automation_id is None or not entry_id:
        yield False
        return
    holder = uuid4().hex
    deadline = monotonic() + TURN_WAIT_SECONDS
    waited = False
    try:
        held = _take_turn(session, automation_id, entry_id, holder)
        while not held and monotonic() < deadline:
            waited = True
            sleep(TURN_POLL_SECONDS)  # looked up here, so a test can stand in for the wait without touching time.sleep
            held = _take_turn(session, automation_id, entry_id, holder)
    except Exception as e:  # noqa: BLE001 — the turn guards against a race; it never stops a run
        rollback = getattr(session, "rollback", None)
        if rollback:
            rollback()
        if logger:
            logger.warning("workflow '%s': couldn't take its turn on entry %s (%s); going ahead", getattr(automation, "slug", "?"), entry_id, e)
        yield waited
        return
    if not held and logger:
        logger.warning("workflow '%s' waited %ss for entry %s and goes ahead anyway", getattr(automation, "slug", "?"), TURN_WAIT_SECONDS, entry_id)
    try:
        yield waited
    finally:
        if held:
            from marvin.db.models.groups.workflow_entry_locks import WorkflowEntryLockModel as Lock

            try:
                session.query(Lock).filter(Lock.automation_id == automation_id, Lock.entry_id == entry_id, Lock.holder == holder).delete(
                    synchronize_session=False
                )
                session.commit()
            except Exception:  # noqa: BLE001 — the lease runs out on its own
                session.rollback()


def _ms_since(started: datetime) -> int:
    return int((datetime.now(UTC) - started).total_seconds() * 1000)


def _entry_context(session, group_id, entry_id) -> dict | None:
    """Load the entry facts conditions and actions reference: type slug, status, title, slug, summary,
    the schema fields (`data`), `metadata` (ids an earlier workflow stored, e.g. a Square link),
    `image` (the featured image's public URL) and `url` (its page on the site)."""
    from marvin.db.models.platform.entries import Entries

    entry = session.get(Entries, entry_id)
    if not entry or entry.group_id != group_id:
        return None
    etype = entry.entry_type.slug if entry.entry_type else None
    return {
        "id": str(entry.id),
        "entry_type": etype,
        "status": entry.status,
        "title": entry.title,
        "slug": entry.slug,
        "summary": getattr(entry, "summary", None),
        # Schema fields, so an action can forward content (`${entry.data.body}` → a newsletter API).
        "data": data if isinstance(data := getattr(entry, "data_json", None), dict) else {},
        "metadata": meta if isinstance(meta := getattr(entry, "metadata_json", None), dict) else {},
        # The featured image's public URL, so an action can hand it on (Square shows it at checkout).
        "image": _featured_image_url(entry),
        # Where the site shows the entry, so an action can link back to it (a newsletter's canonical URL).
        "url": _entry_page_url(session, group_id, entry),
        # The dates every entry has, whatever its type's fields — a wait can count down to them.
        **{key: _utc_iso(getattr(entry, attr, None)) for key, attr in ENTRY_DATES.items()},
    }


# The entry's own dates, as `${entry.<key>}` (stored naive, in UTC).
ENTRY_DATES = {
    "published_at": "published_at",
    "publish_at": "publish_at",
    "expire_at": "expire_at",
    "created_at": "created_at",
    "updated_at": "update_at",
}


def _utc_iso(moment) -> str | None:
    if moment is None:
        return None
    return (moment if moment.tzinfo else moment.replace(tzinfo=UTC)).isoformat()


def _entry_page_url(session, group_id, entry) -> str | None:
    """The entry's page on the workspace's site — absolute when the Canonical URL is set, else the site
    path; None when its type has no page URL pattern (then no site lookup is made)."""
    if not getattr(entry.entry_type, "page_url_pattern", None):
        return None
    from marvin.services.entry_urls import best_entry_url, site_base_url

    return best_entry_url(entry, site_base_url(session, group_id))


def target_entry_context(session, group_id, entity) -> dict:
    """The `entry` a target row is matched and acted on as — the same full facts an event-triggered
    run sees (`data`, `metadata`, `image`), so a condition like `entry.data.status` works per row."""
    from .selector import entity_ref

    return _entry_context(session, group_id, entity.id) or entity_ref(entity)


def target_row_context(session, group_id, kind: str, row) -> dict:
    """What a target row is matched and acted on as: an entry's full facts, or an asset's / resource's."""
    if kind == "entry":
        return target_entry_context(session, group_id, row)
    from .selector import item_ref

    return _item_context(session, group_id, kind, row.id) or item_ref(kind, row)


def _item_collections(session, kind: str, item_id) -> list[str]:
    """The slugs of the collections an asset or resource is in now."""
    from marvin.db.models.platform.collections import Collections
    from marvin.services.collections.smart_collections import _membership

    _model, junction, fk = _membership(kind)
    rows = session.query(Collections.slug).join(junction, junction.collection_id == Collections.id).filter(getattr(junction, fk) == item_id)
    return sorted(slug for (slug,) in rows)


def _item_context(session, group_id, kind: str, item_id) -> dict | None:
    """The asset or resource facts conditions and actions reference (`asset.*` / `resource.*`): name, slug,
    its type, `tags`, `collections` (the slugs of the collections it is in), `metadata`, `url` (an asset's public URL,
    a resource's link) and whether it is in the Trash — plus an asset's file facts (filename, mime_type, file_size,
    width, height, alt_text, checksum)."""
    from marvin.services import trash

    row = session.get(trash.model(kind), item_id)
    if not row or row.group_id != group_id:
        return None
    ctx = {
        "id": str(row.id),
        "name": row.name,
        "slug": row.slug,
        f"{kind}_type": getattr(row, f"{kind}_type", None),
        "description": row.description,
        "tags": [t.slug for t in (getattr(row, "tags", None) or [])],
        "collections": _item_collections(session, kind, row.id),
        "metadata": meta if isinstance(meta := row.metadata_json, dict) else {},
        "trashed": trash.is_trashed(row),
    }
    if kind == "asset":
        from marvin.services.storage.provider_factory import asset_public_url

        try:
            url = asset_public_url(row)
        except Exception:  # noqa: BLE001 — a missing file must never break the workflow context
            url = None
        file = {k: getattr(row, k, None) for k in ("mime_type", "file_size", "width", "height", "alt_text", "checksum")}
        # The asset it was made from (a media step's or the media pipeline's derivative), so a workflow can tell a
        # derivative from an original — `asset.derived_from` must not exist to act on originals only.
        derived_from = str(row.source_asset_id) if row.source_asset_id else ctx["metadata"].get("derived_from") or None
        return {**ctx, "filename": row.original_filename, **file, "url": url, "derived_from": derived_from, "origin": row.origin}
    return {**ctx, "url": row.url, "external_id": row.external_id}


def _item_contexts(session, group_id, event_ctx: dict) -> dict:
    """`asset` / `resource` for the item an event is about (its payload's `asset_id` / `resource_id`) — the
    way `entry_id` binds `entry`, so an asset_uploaded or resource_created trigger reads `${asset.*}`."""
    out = {}
    for kind in ("asset", "resource"):
        if event_ctx.get(f"{kind}_id") and (ctx := _item_context(session, group_id, kind, event_ctx[f"{kind}_id"])):
            out[kind] = ctx
    if event_ctx.get("entity_type") == "member" and event_ctx.get("entity_id") and (ctx := _member_context(session, event_ctx)):
        out["member"] = ctx
    if submission := _form_submission_context(session, group_id, event_ctx):
        out["form_submission"] = submission
    return out


def _member_context(session, event_ctx: dict) -> dict | None:
    """`member` for a member event: the person it is about (its subject — not the admin who added them, who is the
    event's user_id): id, username, name, email, and the role the event names."""
    from marvin.db.models.users.users import Users

    try:
        user = session.get(Users, uuid.UUID(str(event_ctx["entity_id"])))
    except ValueError:
        return None
    if user is None:
        return None
    return {
        "id": str(user.id),
        "username": user.username,
        "name": user.full_name or user.username,
        "email": user.email,
        "role": event_ctx.get("role"),
    }


def _featured_image_url(entry) -> str | None:
    """Same pick as the publishing API's featured asset — a hero/featured image first, else the first
    image by position — skipping pending AI suggestions, which never reach published output."""
    links = sorted(
        (
            ea
            for ea in (getattr(entry, "entry_assets", None) or [])
            if getattr(ea, "asset", None) is not None
            and str(getattr(ea.asset, "mime_type", "") or "").startswith("image/")
            and not (ea.metadata_json or {}).get("suggested")
            and getattr(ea.asset, "trashed_at", None) is None  # nor one in the Trash
        ),
        key=lambda ea: ea.position or 0,
    )
    chosen = next((ea for ea in links if ea.role in ("hero", "featured")), links[0] if links else None)
    if chosen is None:
        return None
    from marvin.services.storage.provider_factory import asset_public_url

    try:
        return asset_public_url(chosen.asset)
    except Exception:  # noqa: BLE001 — a missing image must never break the workflow context
        return None


def _site_context(session, group_id) -> dict:
    """The workspace's site, so a step can hand it on: `${site.url}` is the Canonical URL (None when unset)
    — e.g. the base a newsletter integration makes an issue's relative links absolute against. `${site.app_url}` is
    where the admin app lives (the configured FRONTEND_URL; None while it is the development default), for an email's
    "open the workspace" link."""
    from marvin.services.entry_urls import site_base_url
    from marvin.services.ui_links import ui_base_url

    return {"url": site_base_url(session, group_id), "app_url": ui_base_url()}


def _read_variables(session, group_id) -> dict:
    """The workspace's Variables by slug, less any that shares its name with a Secret: a header's or an integration
    argument's `{{SLUG}}` still resolves to the Secret (as it always has), and a Secret's name in a message stays as written."""
    if group_id is None:
        return {}
    from sqlalchemy import select

    from marvin.db.models.groups.variables import WorkspaceVariable
    from marvin.services.secrets.factory import get_secret_backend

    rows = session.execute(select(WorkspaceVariable.slug, WorkspaceVariable.value).where(WorkspaceVariable.group_id == group_id)).all()
    if not rows:
        return {}
    secrets = set(get_secret_backend().list_slugs(group_id))
    return {slug: value for slug, value in rows if slug not in secrets}


class _Variables(dict):
    """A run's `vars`: the workspace's Variables, read the first time a step asks for one — most runs never do."""

    def __init__(self, session=None, group_id=None) -> None:
        super().__init__()
        self._source = (session, group_id) if session is not None else None

    def _loaded(self) -> "_Variables":
        if self._source is not None:
            session, group_id = self._source
            self._source = None
            dict.update(self, _read_variables(session, group_id))
        return self

    def __contains__(self, key) -> bool:
        return dict.__contains__(self._loaded(), key)

    def __getitem__(self, key):
        return dict.__getitem__(self._loaded(), key)

    def get(self, key, default=None):
        return dict.get(self._loaded(), key, default)

    def __iter__(self):
        return dict.__iter__(self._loaded())

    def __len__(self) -> int:
        return dict.__len__(self._loaded())

    def keys(self):
        return dict.keys(self._loaded())

    def values(self):
        return dict.values(self._loaded())

    def items(self):
        return dict.items(self._loaded())

    def __eq__(self, other) -> bool:
        return dict.__eq__(self._loaded(), other)

    __hash__ = None  # type: ignore[assignment] — a dict: unhashable

    def __repr__(self) -> str:
        return dict.__repr__(self._loaded())


def _variables_context(session, group_id) -> dict:
    """The workspace's Variables, for `{{SHOP_URL}}` or `${vars.SHOP_URL}` in a step's text. Variables only: no Secret is
    read here (see _read_variables)."""
    return _Variables(session, group_id)


# What a template (`${…}`) can read in a run, by namespace — the workflow authoring guide lists these
# (services/automation/authoring.py); test_workflow_authoring checks them against the contexts built here.
TEMPLATE_NAMESPACES: dict[str, str] = {
    "each": "in a repeat: index (from 0), number, count",
    "member": "a member event's person: id, username, name, email, role",
    "input": "a manual run's inputs, by name (the trigger's `inputs`: what the Run form, the API or run_workflow passed)",
    "event": (
        "the triggering event: event_type, entry_id, entity_type, entity_id, payload.<key> (an incoming webhook's body), "
        "before / after / changed_fields (entry_updated), automation_slug (chained / on_error), webhook_slug, "
        "user_id, plus the event's own fields (describe_event)"
    ),
    "entry": "the entry the run acts on (the trigger's, or each target match): id, entry_type, status, title, slug, summary, "
    "data.<field>, metadata.<key>, image (featured image URL), url (its page on the site), and the dates every entry has: "
    "published_at, publish_at (scheduled), expire_at, created_at, updated_at",
    "asset": "the asset the run acts on (an asset event's, or each asset-target match): id, name, slug, asset_type, mime_type, "
    "filename, file_size, width, height, alt_text, checksum (sha256), description, tags, collections (the slugs of the collections it is "
    "in), metadata.<key>, url (its public URL), trashed, "
    "derived_from (the id of the asset it was made from; None for an original), origin (upload | derived | generated)",
    "resource": "the resource the run acts on (a resource event's, or each resource-target match): id, name, slug, resource_type, "
    "description, url, external_id, tags, collections (slugs), metadata.<key>, trashed",
    "form_submission": "a form submission event's (or a submittable entry's) submission: id, form (its name), form_slug, "
    "data.<field>, status, submitted_at, flagged (held for review by submission protection), review_reasons",
    "previous": "the previous step's output",
    "steps": "steps.<id>.output.<key>: an earlier step's output, by its `id` (or its position, from 0)",
    "site": "site.url: the workspace's Canonical URL; site.app_url: where the admin app is (for a link in an email)",
    "vars": "vars.<SLUG>: a workspace Variable (Settings → Variables), also written {{SLUG}} in any step's text; never a Secret",
    "error": "on_failure steps only: error.message, error.code, error.step, error.kind, error.at",
}


def match_context(session, group_id, event_ctx: dict) -> dict:
    """The context an event's automations match and act on: the event, the entry it refers to, and the site."""
    context: dict = {
        "event": event_ctx,
        "previous": {},
        "depth": int(event_ctx.get("reaction_depth", 0)),
        "site": _site_context(session, group_id),
        "vars": _variables_context(session, group_id),
    }
    if event_ctx.get("entry_id"):
        entry_ctx = _entry_context(session, group_id, event_ctx["entry_id"])
        if entry_ctx:
            context["entry"] = entry_ctx
    context.update(_item_contexts(session, group_id, event_ctx))
    return context


def _form_submission_context(session, group_id, event_ctx: dict) -> dict | None:
    """`form_submission` for a run on a submission: a form_submission_received event's (its `submission_id`: the entry
    the public form made, or a legacy Forms row), or any run on an entry of a submittable type — read as it is now,
    like `entry`. It is also what an operation step (classify-form-submission) is handed."""
    from marvin.services import form_submissions

    if event_ctx.get("event_type") == "form_submission_received" and event_ctx.get("submission_id"):
        return form_submissions.load(session, group_id, event_ctx["submission_id"])
    if event_ctx.get("entry_id"):  # an entry of a submittable type is a submission, whatever event woke the run
        from marvin.db.models.platform.entries import Entries

        entry = session.get(Entries, event_ctx["entry_id"])
        if entry is not None and entry.group_id == group_id:
            return form_submissions.from_entry(entry)
    return None


def run_automations_for_event(
    session,
    group_id,
    event_ctx: dict,
    *,
    logger=None,
    run_action: Callable = _registry_run_action,
    recorder=None,
    dry_run: bool = False,
) -> int:
    """Run every enabled automation matching this event. Returns how many ran (best-effort).

    ``event_ctx`` = ``{"event_type", "entry_id"?, "user_id"?, "reaction_depth"?}``. A single automation
    failing (bad action, provider error) is logged and skipped — never raised, so it can't break
    event dispatch. ``reaction_depth`` is threaded into the context so re-emitting executors bound the
    chain (the listener already refuses past MAX_REACTION_DEPTH).

    ``dry_run=True`` resolves each matching automation's actions without executing them and fires no
    ``automation_ran`` event (used to preview what an event *would* trigger).
    """
    from marvin.db.models.groups.automations import WorkspaceAutomationModel
    from marvin.services.events.event_catalog import aliases_of

    recorder = recorder or NullRecorder()
    # Only the workflows listening to this event (`trigger_event`); `_trigger_matches` below still
    # decides the rest (an incoming-webhook slug, a chained/on-error target).
    event_type = event_ctx.get("event_type")
    automations = (
        session.query(WorkspaceAutomationModel)
        .filter(
            WorkspaceAutomationModel.group_id == group_id,
            WorkspaceAutomationModel.enabled.is_(True),
            # an old name a row still holds (stored before the alias migration) counts as the event
            WorkspaceAutomationModel.trigger_event.in_([event_type, *aliases_of(event_type)]),
        )
        .order_by(WorkspaceAutomationModel.created_at, WorkspaceAutomationModel.id)  # the same order every time
        .all()
        if event_type
        else []
    )
    if not automations:
        return 0

    context = match_context(session, group_id, event_ctx)
    depth = context["depth"]

    user_id = event_ctx.get("user_id")
    ran = 0
    # Open the triggering event's chain (or mint one) so every automation that reacts, and everything
    # they re-emit, threads under one correlation id.
    running = _running.get() | _own_chain_workflows(event_ctx)
    with correlation_scope(event_ctx.get("correlation_id")):
        for automation in automations:
            if _run_key(automation) in running:
                continue  # the event comes from this automation's own run (or a reaction to it)
            trig = automation.trigger or {}
            if not _trigger_matches(trig, event_ctx):
                continue
            with _running_scope(automation):
                ran_this, ok, run_id = _run_targets(
                    session,
                    group_id,
                    automation,
                    context,
                    user_id=user_id,
                    authorizer_role=resolve_authorizer_role(session, group_id, getattr(automation, "created_by", None)),
                    logger=logger,
                    run_action=run_action,
                    gate_conditions=True,
                    recorder=recorder,
                    dry_run=dry_run,
                    trigger_kind=trig.get("type", "event"),
                )
                if (ran_this or not ok) and not dry_run:  # not ok with nothing run: the target query failed
                    _announce(session, group_id, automation, ok, depth, user_id, context, run_id=run_id)
            if ran_this:
                ran += 1

    return ran


def _target_context(base_context: dict, kind: str, row_ctx: dict) -> dict:
    """A per-target match context: bind the resolved row as `entry` / `asset` / `resource` and as the event's
    subject (`$event.entity_type` + `$event.<kind>_id`, so steps that default to the current item target it)
    while carrying the rest of the base context."""
    base_event = base_context.get("event", {})
    event = {**base_event, "entity_type": kind, "entity_id": row_ctx["id"], f"{kind}_id": row_ctx["id"]}
    return {**base_context, "event": event, kind: row_ctx}


def _run_targets(
    session,
    group_id,
    automation,
    base_context: dict,
    *,
    user_id,
    authorizer_role,
    logger,
    run_action,
    gate_conditions: bool,
    recorder,
    dry_run: bool = False,
    trigger_kind: str | None = None,
) -> tuple[int, bool, Any]:
    """Run the automation's pipeline over its target set (the `target` selector) — or, with no
    target, over the single trigger context — recording the run + each step.

    Returns ``(ran_count, all_ok, run_id)``; ``run_id`` is the execution row's id (a fresh one when
    the recorder keeps none), the id `automation_started` and the closing ran/failed event share.
    With a `target`, conditions are always applied as the WHERE over the resolved set. With no
    target, `gate_conditions` decides (events gate; a manual Run does not). Capped by the selector —
    a matched set larger than the cap is truncated and logged.
    """
    defn = automation.definition or {}
    conditions = defn.get("conditions")
    target = defn.get("target")
    trigger_type = automation.trigger_type or "event"

    base_context.pop("_error", None)  # an earlier workflow matched by the same event is not this run's failure
    if target:
        from .selector import entity_ref, resolve_target_entities, target_entity

        kind = target_entity(target)
        try:
            entities, total = resolve_target_entities(session, group_id, target, base_context)
        except Exception as e:
            if logger:
                logger.warning("automation '%s' target query failed: %s", automation.slug, e)
            # A run that could not choose its targets failed: recorded and announced, never "ran, no steps".
            base_context["_error"] = f"target query failed: {e}"
            base_context["_step_log"] = []
            exec_id = recorder.start(
                automation, trigger_type, targets_matched=0, capped=False, user_id=user_id, correlation_id=current_correlation_id.get()
            )
            recorder.finish(exec_id, status="failed", error=base_context["_error"], targets_run=0, steps_ok=0, steps_failed=0)
            return 0, False, exec_id or uuid4()
        capped = total > len(entities)
        if logger and capped:
            logger.warning(
                "automation '%s' target matched %d entities; acting on the first %d (cap)",
                automation.slug,
                total,
                len(entities),
            )
        pairs: list[tuple[dict, Any]] = [
            (_target_context(base_context, kind, target_row_context(session, group_id, kind, ent)), entity_ref(ent, kind)) for ent in entities
        ]
        gate = True  # a target's conditions are its WHERE clause — always applied
    else:
        # Non-target: single context. If gated and conditions fail, it's a non-run — don't record.
        if gate_conditions and not matches(conditions, base_context):
            return 0, True, None
        pairs = [(base_context, base_context.get("entry"))]
        total, capped, gate = 1, False, gate_conditions

    exec_id = recorder.start(
        automation,
        trigger_type,
        targets_matched=total,
        capped=capped,
        user_id=user_id,
        correlation_id=current_correlation_id.get(),
    )
    run_id = exec_id or uuid4()

    # Every per-target context is built before any step runs, so gating up front picks the same rows
    # as gating one by one — and tells the "running" announcement how many entries the run acts on.
    runnable = [(i, ctx, ref) for i, (ctx, ref) in enumerate(pairs) if not gate or matches(conditions, ctx)]
    if runnable and not dry_run:
        _announce_start(
            group_id,
            automation,
            run_id,
            trigger_kind or trigger_type,
            target_count=len(runnable) if target else None,
            depth=int(base_context.get("depth", 0)),
            user_id=user_id,
            context=base_context,
        )

    ran, ok_all, steps_ok, steps_failed, parked = 0, True, 0, 0, 0
    # What each step did, across every target — the run's automation_ran / automation_failed names them.
    step_log: list[dict] = []
    base_context["_step_log"] = step_log
    for target_index, ctx, ref in runnable:
        entry_id = (ctx.get("entry") or {}).get("id")
        with _entry_turn(session, automation, entry_id, dry_run=dry_run, logger=logger) as waited:
            if waited:  # another run of this workflow had the entry: act on it as it is now, if it still matches
                fresh = _entry_context(session, group_id, entry_id)
                if fresh is None or (gate and not matches(conditions, {**ctx, "entry": fresh})):
                    if logger:
                        logger.info("workflow '%s': entry %s no longer matches after another run of it; skipped", automation.slug, entry_id)
                    continue
                ctx["entry"] = fresh
            ok, s_ok, s_failed = _run_pipeline(
                session,
                group_id,
                automation,
                ctx,
                user_id=user_id,
                authorizer_role=authorizer_role,
                logger=logger,
                run_action=run_action,
                recorder=recorder,
                exec_id=exec_id,
                target_index=target_index,
                target_ref=ref,
                dry_run=dry_run,
                step_log=step_log,
                gated=gate,
                trigger_kind=trigger_kind or trigger_type,
            )
        if not ok and ctx is not base_context:
            base_context.setdefault("_error", ctx.get("_error"))  # the run reports its first failing target's error
        ok_all = ok_all and ok
        steps_ok += s_ok
        steps_failed += s_failed
        parked += int(ctx.pop("_parked", 0) or 0)
        ran += 1

    status = _run_status(ok_all, steps_ok, parked)
    recorder.finish(
        exec_id,
        status=status,
        error=base_context.get("_error"),
        targets_run=ran,
        steps_ok=steps_ok,
        steps_failed=steps_failed,
        handled=not ok_all and run_handled(step_log),
    )
    return ran, ok_all, run_id


def _run_status(ok: bool, steps_ok: int, parked: int = 0) -> str:
    """success | partial | failed — or waiting, when every step that ran succeeded and a target waits at an approval."""
    if not ok:
        return "partial" if steps_ok else "failed"
    return "waiting" if parked else "success"


def _trigger_matches(trig: dict, event_ctx: dict) -> bool:
    """Does this event fire this trigger? Event triggers match by event name; chained/on-error
    triggers match the automation lifecycle events (optionally targeting a specific automation)."""
    ttype = trig.get("type", "event")
    etype = event_ctx.get("event_type")
    if ttype == "event":
        return trig.get("event") == etype
    if ttype == "incoming_webhook":
        # Fire on an incoming_webhook event; an empty/"any" target matches any webhook, else the slug.
        if etype != "incoming_webhook":
            return False
        target = trig.get("webhook")
        return not target or target == "any" or target == event_ctx.get("webhook_slug")
    if ttype == "chained":
        return etype == "automation_ran" and _target_ok(trig, event_ctx)
    if ttype == "on_error":
        return etype == "automation_failed" and _target_ok(trig, event_ctx)
    return False  # manual / schedule — not event-driven


def _target_ok(trig: dict, event_ctx: dict) -> bool:
    """chained/on-error may target a specific source automation (by slug or id); empty/"any" = all."""
    target = trig.get("automation")
    if not target or target == "any":
        return True
    return target in (event_ctx.get("automation_slug"), event_ctx.get("automation_id"))


def _announce(session, group_id, automation, ok: bool, depth: int, user_id, context: dict, *, run_id=None, retry_attempt: int | None = None) -> None:
    """Emit automation_ran / automation_failed so chained + on-error triggers can react.

    The event is about the workflow; it names what triggered the run (``trigger_entity_*``) and, in
    its message and ``steps``, what each step did. Dispatched at reaction_depth+1 so chains stay
    bounded (the listener refuses past MAX_REACTION_DEPTH). Best-effort — never breaks the run.
    """
    from marvin.services.event_bus_service.event_bus_service import EventBusService
    from marvin.services.event_bus_service.event_types import EventAutomationData, EventTypes

    event_type = EventTypes.automation_ran if ok else EventTypes.automation_failed
    try:
        step_log = context.get("_step_log") or []
        steps = collapse(step_log)
        failed = failed_step(steps)
        EventBusService(bg_tasks=None).dispatch(
            integration_id="automation",
            group_id=group_id,
            event_type=event_type,
            document_data=EventAutomationData(
                automation_id=automation.id,
                automation_slug=automation.slug,
                automation_name=getattr(automation, "name", None),
                execution_id=run_id,
                ok=ok,
                error=None if ok else context.get("_error") or (failed or {}).get("error"),
                workspace_id=group_id,
                steps=steps,
                handled=not ok and run_handled(step_log),
                handling=handlings(step_log),
                retry_attempt=retry_attempt,
                **trigger_ref(context),
            ),
            message=run_message(automation.slug, ok, steps, retry_attempt=retry_attempt),
            user_id=user_id,
            entity_id=automation.id,
            entity_type="automation",
            reaction_depth=depth + 1,
        )
    except Exception:
        _log.warning("could not announce the workflow's run; chained and on-error workflows will not see it", exc_info=True)


def _announce_start(group_id, automation, run_id, trigger: str, *, target_count: int | None, depth: int, user_id, context: dict) -> None:
    """Emit automation_started so the admin sees a run in progress; its ran/failed event carries the same run id.

    Nothing reacts to it (it isn't a workflow trigger), but it goes out at depth+1 like the other
    lifecycle events. Best-effort — never breaks the run.
    """
    from marvin.services.event_bus_service.event_bus_service import EventBusService
    from marvin.services.event_bus_service.event_types import EventAutomationData, EventTypes

    try:
        EventBusService(bg_tasks=None).dispatch(
            integration_id="automation",
            group_id=group_id,
            event_type=EventTypes.automation_started,
            document_data=EventAutomationData(
                automation_id=automation.id,
                automation_slug=automation.slug,
                automation_name=getattr(automation, "name", None),
                execution_id=run_id,
                trigger=trigger,
                target_count=target_count,
                workspace_id=group_id,
                **trigger_ref(context),
            ),
            message=f"Automation '{automation.slug}' started",
            user_id=user_id,
            entity_id=automation.id,
            entity_type="automation",
            reaction_depth=depth + 1,
        )
    except Exception:
        _log.warning("could not announce the workflow's start", exc_info=True)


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


def manual_context(session, group_id, automation, inputs: dict | None, *, user_id=None, dry_run: bool = False) -> dict:
    """What a manual run's steps read: its inputs checked against the trigger's (``${input.<name>}``; RunInputError says
    what is wrong) and the entry an entry input names, bound as ``entry`` like an event's. A run and a look at what it
    would gather (services/automation/selection.py) start from the same one."""
    from .inputs import resolve as resolve_inputs

    values, entry_id = resolve_inputs(session, group_id, automation, inputs, dry_run=dry_run)
    context: dict = {
        "event": {"event_type": "manual", "user_id": str(user_id) if user_id else None, **({"entry_id": entry_id} if entry_id else {})},
        "previous": {},
        "depth": 0,
        "site": _site_context(session, group_id),
        "vars": _variables_context(session, group_id),
        "input": values,
    }
    if entry_id and (entry_ctx := _entry_context(session, group_id, entry_id)):
        context["entry"] = entry_ctx
        if submission := _form_submission_context(session, group_id, context["event"]):
            context["form_submission"] = submission
    return context


def run_automation_now(
    session,
    group_id,
    automation,
    *,
    user_id=None,
    logger=None,
    run_action: Callable = _registry_run_action,
    recorder=None,
    dry_run: bool = False,
    trigger_kind: str = "manual",
    inputs: dict | None = None,
) -> dict:
    """Run one automation on demand (the Manual trigger / Run button) — skips the trigger + condition
    gates (the human explicitly asked for it). No event, so `$event.*` resolves to None; best for
    automations whose steps don't need a specific entry (webhook, handler, reindex, …).
    ``trigger_kind`` says who asked (manual, schedule, chat) on the run's lifecycle events.

    ``inputs`` are a manual trigger's run inputs (services/automation/inputs.py), checked against its declarations
    (RunInputError says what's wrong) and bound as ``${input.<name>}``; an entry input binds ``entry`` like an event's.

    ``dry_run=True`` evaluates the target + conditions and resolves each action's inputs but executes
    nothing (no AI call, no mutation, no webhook POST). It records nothing to the execution history and
    fires no ``automation_ran`` event; instead it returns ``plan`` — the resolved per-step preview.
    """
    context = manual_context(session, group_id, automation, inputs, user_id=user_id, dry_run=dry_run)
    # A dry run captures the resolved plan in memory and persists nothing; a real run uses the caller's
    # recorder (or none).
    dry_recorder = CollectingRecorder() if dry_run else None
    # A manual run roots a fresh chain (no triggering event) so its execution + any re-emitted events
    # share one correlation id.
    with correlation_scope(), _running_scope(automation):
        # Manual run skips conditions when acting on the single (implicit) context — the human asked
        # for it. But when a `target` selects a set, its conditions are the WHERE over that set and
        # DO apply.
        ran, ok, run_id = _run_targets(
            session,
            group_id,
            automation,
            context,
            user_id=user_id,
            authorizer_role=resolve_authorizer_role(session, group_id, getattr(automation, "created_by", None)),
            logger=logger,
            run_action=run_action,
            gate_conditions=False,
            recorder=dry_recorder or recorder or NullRecorder(),
            dry_run=dry_run,
            trigger_kind=trigger_kind,
        )
        if dry_run:
            assert dry_recorder is not None  # set whenever dry_run is True
            return {"ok": ok, "ran": ran, "dry_run": True, "plan": dry_recorder.plan}
        _announce(session, group_id, automation, ok, 0, user_id, context, run_id=run_id)
        return {"ok": ok, "ran": ran, "result": context.get("previous", {})}


def dry_run_for_event(
    session,
    group_id,
    automation,
    event_ctx: dict,
    *,
    logger=None,
    run_action: Callable = _registry_run_action,
) -> dict:
    """Preview what one automation would do for one event, without doing it.

    ``event_ctx`` is the `event` the listener would build (see :mod:`.context`) — a logged event
    replayed, or one synthesized for an entry. The match context is built exactly as the event path
    builds it, and the result reports the trigger match, every condition with the values it compared,
    and ``would_fire``. Steps are resolved against that context even when a gate fails, so the plan
    still shows what a run *would* send. With a `target`, conditions are the per-row WHERE (as on a
    real run), so ``conditions`` is empty and ``would_fire`` means "a row matched".

    Executes nothing, records nothing, fires no events.
    """
    defn = automation.definition or {}
    trig = automation.trigger or {}
    conditions = defn.get("conditions")
    has_target = bool(defn.get("target"))
    context = match_context(session, group_id, event_ctx)
    trigger_matched = _trigger_matches(trig, event_ctx)
    checks = [] if has_target else explain(conditions, context)
    conditions_pass = True if has_target else matches(conditions, context)

    recorder = CollectingRecorder()
    with correlation_scope():
        ran, ok, _ = _run_targets(
            session,
            group_id,
            automation,
            context,
            user_id=event_ctx.get("user_id"),
            authorizer_role=resolve_authorizer_role(session, group_id, getattr(automation, "created_by", None)),
            logger=logger,
            run_action=run_action,
            gate_conditions=False,
            recorder=recorder,
            dry_run=True,
            trigger_kind=trig.get("type", "event"),
        )
    return {
        "ok": ok,
        "ran": ran,
        "dry_run": True,
        "plan": recorder.plan,
        "trigger_matched": trigger_matched,
        "conditions": checks,
        "conditions_pass": conditions_pass,
        "would_fire": trigger_matched and (ran > 0 if has_target else conditions_pass),
    }


def run_step_once(
    session,
    group_id,
    automation,
    step_index: int,
    context: dict,
    *,
    user_id=None,
    logger=None,
    run_action: Callable = _registry_run_action,
) -> AutomationActionError | None:
    """Run one step of an automation on its own, in the context the caller built, under the workflow author's authority; returns
    the step's error, or None when it ran. Nothing is recorded in the workflow's run history and the provider's error policy doesn't
    schedule retries or reviews (only the connection-level notify applies): the caller owns what the step leaves behind. This is
    how Settings › Automation › Results repeats a hand-off (services/automation_results.py: retry)."""
    actions = (automation.definition or {}).get("actions") or []
    context["previous"], context["steps"] = {}, {}
    step = _StepRunner(
        session=session,
        group_id=group_id,
        automation=automation,
        context=context,
        user_id=user_id,
        authorizer_role=resolve_authorizer_role(session, group_id, getattr(automation, "created_by", None)),
        logger=logger,
        run_action=run_action,
        recorder=NullRecorder(),
        exec_id=None,
        target_index=0,
        target_ref=None,
        dry_run=False,
        step_log=None,
        error_mode="connection",
    )
    return step.run(actions[step_index], step_index)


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
    with correlation_scope(event.get("correlation_id")), _running_scope(automation):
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


def _announce_cancelled(session, row, automation, why: str) -> None:
    """A wait that couldn't go on: ``automation_failed`` (its message says why), so an admin alert or an on_error
    workflow can react — nobody should find out from the Runs list alone."""
    if automation is None:
        return
    snap = row.snapshot or {}
    event = dict(snap.get("event") or {})
    step = {"kind": "wait", "id": row.step_id}
    log = [{**step_summary(session, step, error=why), "outcome": "cancelled"}]
    context = {"event": event, "entry": snap.get("entry") or {}, "_error": why, "_step_log": log}
    depth = int(event.get("reaction_depth", 0) or 0)
    _announce(session, row.group_id, automation, False, depth, event.get("user_id"), context, run_id=row.execution_id)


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
    with correlation_scope(event.get("correlation_id")), _running_scope(automation):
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
