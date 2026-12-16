"""What a run can read: the entry, item, member, form, site and variables contexts behind ${...} and conditions."""

import uuid
from datetime import UTC

from marvin.core.root_logger import get_logger

logger = get_logger(__name__)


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
            logger.warning("asset %s: could not build its public URL; ${asset.url} is empty for this run", row.id, exc_info=True)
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
        logger.warning(
            "entry %s: could not build its featured image URL; ${entry.image} is empty for this run", getattr(entry, "id", "?"), exc_info=True
        )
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
    the public form made), or any run on an entry of a submittable type — read as it is now,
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


def _target_context(base_context: dict, kind: str, row_ctx: dict) -> dict:
    """A per-target match context: bind the resolved row as `entry` / `asset` / `resource` and as the event's
    subject (`$event.entity_type` + `$event.<kind>_id`, so steps that default to the current item target it)
    while carrying the rest of the base context."""
    base_event = base_context.get("event", {})
    event = {**base_event, "entity_type": kind, "entity_id": row_ctx["id"], f"{kind}_id": row_ctx["id"]}
    return {**base_context, "event": event, kind: row_ctx}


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
