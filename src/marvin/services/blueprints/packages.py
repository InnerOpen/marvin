"""Packages: install, preview, group, export, switch on and remove a labelled bundle of blueprints.

A package (`schemas/platform/packages.py`) is a list of blueprints under one name. Installing applies them with `apply_many`, so the rules
are the blueprints' own: create what is missing, never overwrite what exists, and everything that acts when on starts **disabled**. Each
row created is stamped with the package's slug (`source_package`), which is what groups it on the Workflows page. The whole manifest is kept
so the package can be downloaded again as it was installed.

Nothing here commits, except a Playbook (which brings files, so its writers commit): the caller commits the rest once it has the result, and a
preview rolls its work back instead and only checks a Playbook.
"""

from __future__ import annotations

import json

from pydantic import ValidationError
from sqlalchemy.orm.attributes import flag_modified

from marvin.core.root_logger import get_logger
from marvin.schemas.platform.blueprints import Blueprint, BlueprintApplyResult
from marvin.schemas.platform.packages import (
    MAX_MANIFEST_BYTES,
    PackageEnableResult,
    PackageExportRequest,
    PackageItem,
    PackageManifest,
    PackagePlace,
    PackageRead,
    PackageResult,
    SidebarPlace,
)
from marvin.schemas.platform.views import ViewRead, ViewSummary
from marvin.schemas.platform.wizards import WizardRead, WizardSummary
from marvin.services.playbooks import PLAYBOOK_STATUS
from marvin.services.playbooks.blueprint import PROVENANCE_KEY

from .apply import apply_many

logger = get_logger(__name__)

#: Columns an entry type / collection blueprint may carry out of this workspace's own rows. Ids, the workspace and timestamps are not here.
ENTRY_TYPE_COLUMNS = (
    "name", "icon", "color", "description", "sort_order", "is_rendered", "schema_json", "rendering_json", "capabilities_json", "recipe_json",
    "page_url_pattern", "templates_json", "picture_presets_json",
)  # fmt: skip
COLLECTION_COLUMNS = (
    "name",
    "description",
    "icon",
    "color",
    "sort_order",
    "is_smart",
    "smart_rules",
    "target_type",
    "is_public",
    "in_sidebar",
    "metadata_json",
)


#: What a Playbook in a package does on install, said where the person reads the preview.
PLAYBOOK_NOTE = "arrives as a draft; read it and publish it on the Playbooks page before agents can use it"


class PackageError(ValueError):
    """Something wrong with the package or the request, in words the person can act on."""


def _models() -> dict:
    from marvin.db.models.app_users import AppRecordTypes
    from marvin.db.models.groups.automations import WorkspaceAutomationModel
    from marvin.db.models.groups.incoming_webhooks import WorkspaceIncomingWebhookModel
    from marvin.db.models.platform.collections import Collections
    from marvin.db.models.platform.scheduled_tasks import ScheduledTaskModel

    return {
        "record_type": AppRecordTypes,
        "workflow": WorkspaceAutomationModel,
        "collection": Collections,
        "scheduled_task": ScheduledTaskModel,
        "incoming_webhook": WorkspaceIncomingWebhookModel,
    }


def _package_row(session, group_id, slug: str):
    from marvin.db.models.groups.packages import WorkspacePackageModel

    return session.query(WorkspacePackageModel).filter_by(group_id=group_id, slug=slug).first()


# --- reading a file ---------------------------------------------------------------------------------------------------------------------


def parse_manifest(raw: str | bytes | dict) -> PackageManifest:
    """A package file (or its parsed JSON) as a manifest, or a PackageError saying what is wrong with it."""
    if isinstance(raw, dict):
        data = raw
        if len(json.dumps(raw)) > MAX_MANIFEST_BYTES:
            raise PackageError(f"the package is larger than {MAX_MANIFEST_BYTES // 1_000_000} MB")
    else:
        if len(raw) > MAX_MANIFEST_BYTES:
            raise PackageError(f"the package is larger than {MAX_MANIFEST_BYTES // 1_000_000} MB")
        try:
            data = json.loads(raw)
        except ValueError as e:
            raise PackageError(f"this is not a package file (not valid JSON: {e})") from e
    if not isinstance(data, dict):
        raise PackageError("this is not a package file (expected a JSON object)")
    try:
        return PackageManifest.model_validate(data)
    except ValidationError as e:
        raise PackageError("; ".join(_readable(err) for err in e.errors()[:6])) from e


def _readable(err: dict) -> str:
    where = ".".join(str(part) for part in err["loc"] if part != "__root__")
    return f"{where}: {err['msg']}".removeprefix("Value error, ") if where else err["msg"].removeprefix("Value error, ")


# --- preview and install ----------------------------------------------------------------------------------------------------------------


def workflow_summary(definition: dict | None) -> str:
    """When a workflow runs and what its steps are, in one line, so whoever installs it can read what they would be switching on."""
    definition = definition or {}
    trigger = definition.get("trigger") or {}
    kind = trigger.get("type")
    when = {"manual": "run by hand", "schedule": "on a schedule"}.get(kind) or (
        f"on {trigger.get('event')}" if trigger.get("event") else (kind or "no trigger")
    )
    steps = [str(a.get("kind") or "step") for a in definition.get("actions") or []]
    return f"{when}: {', '.join(steps)}" if steps else when


def _item(blueprint: Blueprint, result: BlueprintApplyResult, *, preview: bool) -> PackageItem:
    if result.created:
        status = "create" if preview else "created"
    elif result.updated:
        status = "update" if preview else "updated"
    elif result.needs_confirmation:
        status = "edited"
    elif result.left == "current":
        status = "current"
    elif result.left == "exists":
        status = "exists"
    else:
        status = "blocked"
    summary = workflow_summary((blueprint.payload or {}).get("definition")) if blueprint.kind == "workflow" else ""
    if blueprint.kind == "playbook":
        summary = PLAYBOOK_NOTE
    if blueprint.kind == "wizard":
        summary = f"{len((blueprint.payload or {}).get('steps') or [])} steps"
    if blueprint.kind == "view":
        summary = f"{(blueprint.payload or {}).get('kind') or 'view'} of a {(blueprint.payload or {}).get('entry_type') or 'entry'}"
    return PackageItem(
        slug=result.slug, kind=blueprint.kind, name=result.name or blueprint.name, status=status, detail=result.detail or "", summary=summary
    )


def _result(manifest: PackageManifest, results: list[BlueprintApplyResult], *, preview: bool) -> PackageResult:
    by_key = {(b.kind, b.slug): b for b in manifest.blueprints}
    items = [_item(by_key[(r.kind, r.slug)], r, preview=preview) for r in results if (r.kind, r.slug) in by_key]
    made = ("create", "created")
    return PackageResult(
        package=manifest.slug,
        name=manifest.name,
        items=items,
        created=sum(i.status in made for i in items),
        existing=sum(i.status == "exists" for i in items),
        blocked=sum(i.status == "blocked" for i in items),
        updated=sum(i.status in ("update", "updated") for i in items),
        current=sum(i.status == "current" for i in items),
        edited=sum(i.status == "edited" for i in items),
    )


def preview(session, group_id, manifest: PackageManifest, actor_id=None) -> PackageResult:
    """What installing would do, per blueprint. Applies for real inside the transaction and rolls it back, so the answer is exactly what an
    install would do (requirements, existing slugs, a workflow that fails validation) and nothing is left behind. A Playbook is the one kind
    whose apply commits, so it is only checked here (is the name free?), never made."""
    rest = [b for b in manifest.blueprints if b.kind not in APPLIED_APART]
    results = apply_many(session, group_id, rest, actor_id=actor_id, event_bus=None, package=manifest.slug)
    results += [_playbook_outcome(session, group_id, b) for b in manifest.blueprints if b.kind == "playbook"]
    results += _kept_outcomes(session, group_id, manifest)
    outcome = _result(manifest, results, preview=True)
    session.rollback()
    return outcome


#: Kinds that are only data kept in the package's manifest (no row of their own): a guided setup, a view of an entry.
KEPT_KINDS = ("wizard", "view")
#: Kinds whose install `apply_many` does not do: a Playbook commits its own row and the kept kinds are data in the manifest.
APPLIED_APART = ("playbook", *KEPT_KINDS)


def _kept_outcomes(session, group_id, manifest: PackageManifest) -> list[BlueprintApplyResult]:
    """A wizard or a view creates no row: installing keeps its definition in the package's manifest, replacing this package's one of the same
    kind and slug. A slug another package already brings is refused, because each is opened by its slug. One this package already brought is
    ``current`` when the file's definition is the stored one (compared whole: its name, its steps, everything) and ``updated`` when it is not."""
    out = []
    for kind in KEPT_KINDS:
        own = _own_kept(session, group_id, manifest.slug, kind)
        taken = {slug: name for slug, name, _ in _kept_rows(session, group_id, kind) if slug not in own}
        for blueprint in (b for b in manifest.blueprints if b.kind == kind):
            result = BlueprintApplyResult(slug=blueprint.slug, kind=kind, created=False, name=blueprint.name)
            if blueprint.slug in taken:
                result.detail = f"a {kind} with slug '{blueprint.slug}' is already brought by the package '{taken[blueprint.slug]}'"
            elif blueprint.slug not in own:
                result.created = True
            elif own[blueprint.slug] == blueprint.model_dump(mode="json", by_alias=True):  # as _keep stores it
                result.leave("current", "already up to date")
            else:
                result.updated = True
                result.detail = "replaces this package's earlier version"
            out.append(result)
    return out


def _kept_clash(results: list[BlueprintApplyResult]) -> BlueprintApplyResult | None:
    """The first kept wizard or view that cannot be installed (its slug is another package's): neither new, replaced nor already there."""
    return next((r for r in results if not (r.created or r.updated or r.left)), None)


def _own_kept(session, group_id, package_slug: str, kind: str) -> dict[str, dict]:
    """This package's stored blueprints of a kept kind, by slug."""
    return {b["slug"]: b for row, b in _kept_blueprints(session, group_id, kind) if row.slug == package_slug}


def _kept_rows(session, group_id, kind: str) -> list[tuple[str, str, str]]:
    """(blueprint slug, package name, package slug) for every blueprint of this kept kind in the workspace's stored manifests."""
    return [(b["slug"], row.name, row.slug) for row, b in _kept_blueprints(session, group_id, kind)]


def _playbook_outcome(session, group_id, blueprint: Blueprint) -> BlueprintApplyResult:
    """What installing this Playbook would do, from the same checks the install makes before it creates anything."""
    from .playbook_apply import applied_row, blueprint_conflict

    result = BlueprintApplyResult(slug=blueprint.slug, kind="playbook", created=False, name=blueprint.name)
    if applied_row(session, group_id, blueprint) is not None:
        result.leave("exists", f"a playbook with slug '{blueprint.slug}' already exists — left as it is")
    elif conflict := blueprint_conflict(session, group_id, blueprint):
        result.detail = conflict
    else:
        result.created = True
    return result


def install(session, group_id, manifest: PackageManifest, actor_id=None, event_bus=None) -> PackageResult:
    """Apply the blueprints (stamped with the package) and keep the manifest. Installing a slug again adds what is missing; what exists is left."""
    kept_results = _kept_outcomes(session, group_id, manifest)
    if clash := _kept_clash(kept_results):
        raise PackageError(clash.detail or f"the {clash.kind} '{clash.slug}' cannot be installed")
    rest = [b for b in manifest.blueprints if b.kind not in KEPT_KINDS]
    results = apply_many(session, group_id, rest, actor_id=actor_id, event_bus=event_bus, package=manifest.slug)
    results += kept_results
    _keep(session, group_id, manifest, actor_id)
    logger.info("Package '%s' installed to %s: %s", manifest.slug, group_id, [(r.kind, r.slug, r.created) for r in results])
    return _result(manifest, results, preview=False)


def update(
    session, group_id, manifest: PackageManifest, *, replace_edits: bool = False, preview_only: bool = False, actor_id=None, event_bus=None
) -> PackageResult:
    """Bring an installed package up to this file: what is missing is created (workflows disabled, as install does), and what is already here is
    updated where that is safe, so a release reaches the workspace without hand-patching.

    * a **workflow** this package installed has its steps replaced (its on/off state is kept); one changed in this workspace is reported as
      `edited` and left unless `replace_edits`; one that already matches is re-stamped so it no longer reads as edited. A name that differs
      from the file's counts as a change made here, too: reported, and replaced only with `replace_edits`;
    * an **entry type** only gains: the fields, select options, `children` lookups, picture presets and templates it lacks
      (see ``apply.update_entry_type``);
    * an **entry_fields** blueprint adds the fields the type lacks, and with `relax` loosens a field the type already has (required ->
      optional, new help text) and nothing else about it: reported as `updated` with each field named, `current` when they already match;
    * a **Playbook** this package installed has its text and files replaced, keeping its id and status; a Playbook of that name that the package
      did not install is left alone and said so;
    * a guided setup and a view are replaced, as on install, when the file's differs from the stored one (`current` when it does not); everything
      else is as install leaves it.

    Nothing with a row of its own is ever removed (a workflow, an entry type, a field, a Playbook). A guided setup or a view is only data in the
    stored file, so one this file no longer lists is gone once the file is kept: how a package folds two setups into one. A preview applies
    everything inside the transaction and rolls it back, except a Playbook (whose writers commit): that one is only compared."""

    from .apply import _existing, update_blueprint, update_entry_type
    from .playbook_apply import applied_row, state_of, update_playbook

    kept_results = _kept_outcomes(session, group_id, manifest)
    if clash := _kept_clash(kept_results):
        raise PackageError(clash.detail or f"the {clash.kind} '{clash.slug}' cannot be installed")
    playbooks = [b for b in manifest.blueprints if b.kind == "playbook"]
    rest = [b for b in manifest.blueprints if b.kind not in KEPT_KINDS and b.kind != "playbook"]
    results = apply_many(session, group_id, rest, actor_id=actor_id, event_bus=event_bus, package=manifest.slug)
    by_slug = {(r.kind, r.slug): r for r in results}
    for blueprint in rest:
        if blueprint.kind == "entry_fields" and (blueprint.payload or {}).get("relax"):
            # The type already matches (every field here, nothing left to loosen): as current as an entry type that gained nothing.
            if (found := by_slug.get((blueprint.kind, blueprint.slug))) is not None and found.left == "exists":
                found.leave("current", "already up to date")
            continue
        if blueprint.kind not in ("workflow", "entry_type", "record_type"):
            continue
        made = by_slug[(blueprint.kind, blueprint.slug)]
        if made.created or made.left != "exists":
            continue  # new here (created) or refused (blocked): as install says
        row = _existing(session, group_id, blueprint, blueprint.slug)
        if row is None:
            continue
        if blueprint.kind == "workflow":
            if getattr(row, "source_package", None) != manifest.slug:
                made.leave("exists", "a workflow with this slug is here and this package did not install it — left as it is")
                continue
            done = update_blueprint(session, group_id, blueprint, None, replace_edits, actor_id=actor_id, event_bus=event_bus)
            done = _settle_name(session, group_id, row, blueprint, done, replace_edits)
        elif blueprint.kind == "record_type":
            from marvin.services.app_users.record_types import update as update_record_type

            done = update_record_type(session, group_id, blueprint, row, manifest.slug)
        else:
            done = update_entry_type(session, group_id, blueprint, row)
        results[results.index(made)] = done.model_copy(update={"name": done.name or made.name, "slug": blueprint.slug, "kind": blueprint.kind})
    for blueprint in playbooks:
        row = applied_row(session, group_id, blueprint)
        if row is None:
            results += (
                [_playbook_outcome(session, group_id, blueprint)]
                if preview_only
                else apply_many(session, group_id, [blueprint], actor_id=actor_id, event_bus=event_bus, package=manifest.slug)
            )
        elif preview_only:  # a Playbook's update commits, so a preview only compares
            state = state_of(session, row, blueprint)
            found = BlueprintApplyResult(slug=blueprint.slug, kind="playbook", created=False, name=blueprint.name)
            if state == "current":
                found.leave("current", "already up to date")
            elif state in ("update",):
                found.updated = True
            else:
                found.needs_confirmation = not replace_edits
                found.updated = replace_edits
                found.detail = "This Playbook was changed in this workspace; updating replaces those changes."
            results.append(found)
        else:
            results.append(update_playbook(session, group_id, blueprint, row, None, actor_id, replace_edits, event_bus, package_slug=manifest.slug))
    results += kept_results
    if preview_only:
        outcome = _result(manifest, results, preview=True)
        session.rollback()
        return outcome
    _keep(session, group_id, manifest, actor_id)
    logger.info("Package '%s' updated in %s: %s", manifest.slug, group_id, [(r.kind, r.slug, r.created, r.updated) for r in results])
    return _result(manifest, results, preview=False)


def _settle_name(session, group_id, row, blueprint: Blueprint, done: BlueprintApplyResult, replace_edits: bool) -> BlueprintApplyResult:
    """A workflow is its name as well as its steps: "up to date" has to mean both. `update_blueprint` compares the steps; this compares the
    name the file gives (as an install would make it, parameters filled in) with the workspace's. Nothing records which name the package
    installed, so a name that differs may be the file's new one or one typed here: it is never overwritten unless the update says to replace
    changes, and until then the report says so (`edited` when the steps matched, a note on the line when they were replaced). Takes `done` as
    it came from `update_blueprint` and returns what to report."""
    if done.needs_confirmation or not (done.updated or done.left == "current"):
        return done  # held for its steps' sake, or not an update at all (invalid, blocked)
    from .apply import _declared_and_existing

    declared, _ = _declared_and_existing(session, group_id, blueprint, None)
    wanted = (declared or {}).get("name")
    if not wanted or wanted == row.name:
        return done
    if replace_edits:
        was, row.name = row.name, wanted
        done.name = wanted
        if done.updated:
            done.detail += f", renamed from '{was}'"
        else:
            done.updated, done.detail = True, f"renamed from '{was}' (the steps already matched)"
    elif done.updated:
        done.detail += f"; its name stays '{row.name}' (the file's is '{wanted}': update with replace changes to take it)"
    else:
        done.needs_confirmation = True
        done.detail = f"The file names this workflow '{wanted}' and here it is '{row.name}'; updating with replace changes renames it."
    return done


def _keep(session, group_id, manifest: PackageManifest, actor_id=None) -> None:
    from marvin.db.models.groups.packages import WorkspacePackageModel

    stored = manifest.model_dump(mode="json", by_alias=True)
    row = _package_row(session, group_id, manifest.slug)
    if row is None:
        session.add(
            WorkspacePackageModel(
                group_id=group_id,
                slug=manifest.slug,
                name=manifest.name,
                description=manifest.description,
                version=manifest.version,
                manifest=stored,
                created_by=actor_id,
            )
        )
    else:
        row.name, row.description, row.version, row.manifest = manifest.name, manifest.description, manifest.version, stored
    session.flush()


# --- listing, downloading, switching on, removing -----------------------------------------------------------------------------------------


def list_packages(session, group_id) -> list[PackageRead]:
    from marvin.db.models.groups.packages import WorkspacePackageModel

    models = _models()
    rows = session.query(WorkspacePackageModel).filter_by(group_id=group_id).order_by(WorkspacePackageModel.name).all()
    return [_read(session, group_id, row, models) for row in rows]


def _read(session, group_id, row, models: dict) -> PackageRead:
    def count(kind: str, *extra) -> int:
        model = models[kind]
        return session.query(model).filter(model.group_id == group_id, model.source_package == row.slug, *extra).count()

    playbooks = _playbooks_of(session, group_id, row.slug)
    return PackageRead(
        slug=row.slug,
        name=row.name,
        description=row.description,
        version=row.version,
        entry_types=[b["slug"] for b in (row.manifest or {}).get("blueprints", []) if b.get("kind") == "entry_type"],
        playbooks=[b["slug"] for b in (row.manifest or {}).get("blueprints", []) if b.get("kind") == "playbook"],
        playbooks_published=sum(1 for entry in playbooks if entry.status == PLAYBOOK_STATUS),
        wizards=[b["slug"] for b in (row.manifest or {}).get("blueprints", []) if b.get("kind") == "wizard"],
        views=[b["slug"] for b in (row.manifest or {}).get("blueprints", []) if b.get("kind") == "view"],
        workflows=count("workflow"),
        workflows_on=count("workflow", models["workflow"].enabled.is_(True)),
        collections=count("collection"),
        scheduled_tasks=count("scheduled_task"),
        incoming_webhooks=count("incoming_webhook"),
        sidebar=row.sidebar,
    )


def sidebar_places(session, group_id) -> list[PackagePlace]:
    """Where the sidebar puts each installed package. Read on every page, so it reads the package rows alone, not what they hold."""
    from marvin.db.models.groups.packages import WorkspacePackageModel

    rows = session.query(WorkspacePackageModel).filter_by(group_id=group_id).order_by(WorkspacePackageModel.name).all()
    return [PackagePlace(slug=row.slug, name=row.name, sidebar=row.sidebar) for row in rows]


def set_sidebar(session, group_id, slug: str, place: SidebarPlace) -> PackageRead:
    """Choose where the sidebar shows the package. Kept on the package's row, which an update or a re-install leaves as it is."""
    row = _package_row(session, group_id, slug)
    if row is None:
        raise LookupError(f"No package '{slug}'.")
    row.sidebar = place
    session.flush()
    return _read(session, group_id, row, _models())


def _playbooks_of(session, group_id, package_slug: str) -> list:
    """The Playbook entries this package made here: they carry its slug in their install record, a person's own Playbook of that name does not."""
    from marvin.services.playbooks import all_playbooks

    return [e for e in all_playbooks(session, group_id) if ((e.metadata_json or {}).get(PROVENANCE_KEY) or {}).get("package") == package_slug]


def manifest_of(session, group_id, slug: str) -> PackageManifest:
    row = _package_row(session, group_id, slug)
    if row is None:
        raise LookupError(f"No package '{slug}'.")
    return PackageManifest.model_validate(row.manifest)


def enable(session, group_id, slug: str, actor_id=None, event_bus=None) -> PackageEnableResult:
    """Switch on the package's workflows, the one deliberate step after an install (a workflow runs with its installer's privileges). Scheduled
    tasks and webhooks stay as they are: a task needs its schedule computed and a webhook needs a token minted, both done where they live."""
    from marvin.services.automation.toggle import VIA_UI, WORKFLOW, find, set_enabled

    if _package_row(session, group_id, slug) is None:
        raise LookupError(f"No package '{slug}'.")
    workflow = _models()["workflow"]
    on = already = 0
    for row in session.query(workflow).filter(workflow.group_id == group_id, workflow.source_package == slug).order_by(workflow.slug).all():
        target = find(session, group_id, WORKFLOW, row.id)
        if target is None:
            continue
        try:
            switched = set_enabled(session, group_id, target, True, actor_id=actor_id, via=VIA_UI, reason=f"package {slug}", event_bus=event_bus)
        except Exception as e:  # noqa: BLE001 - whatever stops a workflow switching on is what the person needs told
            raise PackageError(f"'{row.slug}' could not be switched on: {e}") from e
        on, already = on + switched, already + (not switched)
    return PackageEnableResult(switched_on=on, already_on=already)


def remove(session, group_id, slug: str) -> int:
    """Ungroup: the rows stay exactly as they are, in no package; the package record goes. Returns how many rows were ungrouped."""
    row = _package_row(session, group_id, slug)
    if row is None:
        raise LookupError(f"No package '{slug}'.")
    ungrouped = 0
    for model in _models().values():
        ungrouped += (
            session.query(model)
            .filter(model.group_id == group_id, model.source_package == slug)
            .update({"source_package": None}, synchronize_session=False)
        )
    for entry in _playbooks_of(session, group_id, slug):
        installed = {k: v for k, v in entry.metadata_json[PROVENANCE_KEY].items() if k != "package"}
        entry.metadata_json = {**entry.metadata_json, PROVENANCE_KEY: installed}
        flag_modified(entry, "metadata_json")
        ungrouped += 1
    session.delete(row)
    session.flush()
    return ungrouped


# --- building a package from what the workspace already has --------------------------------------------------------------------------------


def _carry(row, columns: tuple[str, ...]) -> dict:
    return {c: getattr(row, c) for c in columns if getattr(row, c, None) is not None}


def _blueprint_for(kind: str, row, payload: dict) -> Blueprint:
    return Blueprint(kind=kind, slug=row.slug, name=row.name, description=getattr(row, "description", None) or "", payload=payload)


def export(session, group_id, request: PackageExportRequest, actor_id=None) -> PackageManifest:
    """Bundle chosen workflows, entry types and collections of this workspace into a manifest. With `adopt`, also group the chosen workflows and
    collections into the package here (nothing is recreated) and keep the manifest. Ids and secret values are refused, not silently dropped."""
    models = _models()
    from marvin.db.models.platform.entry_types import EntryTypes

    blueprints: list[Blueprint] = []
    adopted = []

    def fetch(model, slug: str, noun: str):
        row = session.query(model).filter_by(group_id=group_id, slug=slug).first()
        if row is None:
            raise PackageError(f"there is no {noun} '{slug}' in this workspace")
        return row

    for slug in request.entry_types:
        row = fetch(EntryTypes, slug, "entry type")
        if row.is_system:
            raise PackageError(f"'{slug}' is a built-in entry type and is not packaged")
        blueprints.append(_blueprint_for("entry_type", row, _carry(row, ENTRY_TYPE_COLUMNS)))
    for slug in request.collections:
        row = fetch(models["collection"], slug, "collection")
        if row.is_system:
            raise PackageError(f"'{slug}' is a built-in collection and is not packaged")
        blueprints.append(_blueprint_for("collection", row, _carry(row, COLLECTION_COLUMNS)))
        adopted.append(row)
    for slug in request.workflows:
        row = fetch(models["workflow"], slug, "workflow")
        blueprints.append(_blueprint_for("workflow", row, {"name": row.name, "definition": row.definition or {}}))
        adopted.append(row)

    if not blueprints:
        raise PackageError("choose at least one workflow, entry type or collection")
    try:
        manifest = PackageManifest(
            slug=request.slug, name=request.name, description=request.description, version=request.version, blueprints=blueprints
        )
    except ValidationError as e:
        raise PackageError("; ".join(_readable(err) for err in e.errors()[:6])) from e

    if request.adopt:
        taken = [r.slug for r in adopted if r.source_package not in (None, request.slug)]
        if taken:
            raise PackageError(f"already in another package: {', '.join(taken)}")
        for row in adopted:
            row.source_package = request.slug
        _keep(session, group_id, manifest, actor_id)
    return manifest


# --- wizards: read-only, for anyone in the workspace ------------------------------------------------------------------------------------


def list_wizards(session, group_id, entry_type: str | None = None) -> list[WizardSummary]:
    """The guided setups the workspace's packages bring, by name. `entry_type` keeps only those with a button on that type's entries."""
    wizards = (_wizard_of(b, row, with_definition=False) for row, b in _kept_blueprints(session, group_id, "wizard"))
    if entry_type is None:
        return sorted(wizards, key=lambda w: w.name.lower())
    here = []
    for w in wizards:
        if (match := next((b for b in w.buttons if b.entry_type == entry_type), None)) is not None:
            here.append(w.model_copy(update={"button": match}))  # the button on this type, when the wizard has one on several
    return sorted(here, key=lambda w: w.name.lower())


def get_wizard(session, group_id, slug: str) -> WizardRead | None:
    found = next(((row, b) for row, b in _kept_blueprints(session, group_id, "wizard") if b["slug"] == slug), None)
    return _wizard_of(found[1], found[0], with_definition=True) if found else None


def _kept_blueprints(session, group_id, kind: str):
    """(package row, blueprint) for every blueprint of a kept kind (wizard, view) in the workspace's stored manifests."""
    from marvin.db.models.groups.packages import WorkspacePackageModel

    for row in session.query(WorkspacePackageModel).filter_by(group_id=group_id).all():
        for blueprint in (row.manifest or {}).get("blueprints", []):
            if blueprint.get("kind") == kind:
                yield row, blueprint


def _wizard_of(blueprint: dict, row, *, with_definition: bool):
    payload = blueprint.get("payload") or {}
    raw_button = payload.get("button")
    buttons = [b for b in (raw_button if isinstance(raw_button, list) else [raw_button]) if b]
    fields = {
        "slug": blueprint["slug"],
        "name": payload.get("title") or blueprint.get("name") or blueprint["slug"],
        "description": payload.get("description") or blueprint.get("description") or "",
        "steps": len(payload.get("steps") or []),
        "package": row.slug,
        "package_name": row.name,
        "button": buttons[0] if buttons else None,
        "buttons": buttons,
    }
    return WizardRead(**fields, definition=payload) if with_definition else WizardSummary(**fields)


# --- views: read-only, for anyone in the workspace --------------------------------------------------------------------------------------


def list_views(session, group_id, entry_type: str | None = None, spine_type: str | None = None, with_definition: bool = False) -> list[ViewRead]:
    """The views the workspace's packages bring, by name. `entry_type` keeps only the views *of* that type (what an entry's page offers as a
    button); `spine_type` only those whose spine is that type (what an entry of the spine type is laid out in: a beat's cue lists come from
    there) and then carries each definition, as does `with_definition`, so a page needs one call, not one per view. Without them a view's
    definition carries only its `sidebar` key, when it has one: what the sidebar needs to link to it on every page, without the lanes."""
    full = with_definition or spine_type is not None
    views = (_view_of(b, row, with_definition=True) for row, b in _kept_blueprints(session, group_id, "view"))
    kept = [
        v
        for v in views
        if (entry_type is None or v.entry_type == entry_type)
        and (spine_type is None or (v.definition.get("spine") or {}).get("entry_type") == spine_type)
    ]
    if not full:
        kept = [v.model_copy(update={"definition": _listed(v.definition)}) for v in kept]
    return sorted(kept, key=lambda v: v.name.lower())


def _listed(definition: dict) -> dict:
    """What the views list carries of a definition: `sidebar` alone, when it is on (true or an object, even an empty one)."""
    return {"sidebar": definition["sidebar"]} if definition.get("sidebar") not in (None, False) else {}


def get_view(session, group_id, slug: str) -> ViewRead | None:
    found = next(((row, b) for row, b in _kept_blueprints(session, group_id, "view") if b["slug"] == slug), None)
    return _view_of(found[1], found[0], with_definition=True) if found else None


def _view_of(blueprint: dict, row, *, with_definition: bool):
    payload = blueprint.get("payload") or {}
    fields = {
        "slug": blueprint["slug"],
        "name": payload.get("title") or blueprint.get("name") or blueprint["slug"],
        "kind": payload.get("kind") or "",
        "entry_type": payload.get("entry_type") or "",
        "package": row.slug,
        "package_name": row.name,
    }
    return ViewRead(**fields, definition=payload) if with_definition else ViewSummary(**fields)
