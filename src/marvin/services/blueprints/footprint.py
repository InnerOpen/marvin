"""An integration's footprint: everything its blueprints installed in a workspace.

Rows made by a blueprint carry ``source_integration_id`` (see ``InstalledByMixin``), so each kind is one
filtered select and the five of them go to the database as a single UNION ALL. Playbooks are entries, which have no such
columns: theirs is ``metadata_json["installedBy"]``, listed apart by ``playbooks_of``. Entry-type fields and form
settings are different: ``entry_fields`` blueprints change an existing row and leave no mark on it, so the
only honest answer is "the integration's field blueprints whose fields, settings and loosened fields are all in place on the
type now" (the same test the card's ticks use). A workspace that added the same fields by hand reads the same.
"""

from dataclasses import dataclass

import sqlalchemy as sa

from marvin.schemas.platform.blueprints import Blueprint

from .apply import BlueprintParameterError, _fields_target, _nothing_to_do, resolve_parameters, substitute
from .catalog import list_blueprints

#: The kinds listed, keyed as the API names them. Order is the order a card shows them in.
KINDS = ("workflows", "incoming_webhooks", "outgoing_webhooks", "scheduled_tasks", "collections")


@dataclass(frozen=True)
class FootprintItem:
    id: object
    name: str
    enabled: bool | None  # None: the kind has no on/off (collections)


#: What a field blueprint did to a type, weakest to strongest: a type several of them touched is said once, with the last that applies.
_VERBS = ("Set form settings on", "Loosened fields on", "Added fields to")


@dataclass(frozen=True)
class FieldChange:
    entry_type_slug: str
    entry_type_name: str
    label: str


def _selects(group_id, integration_id):
    from marvin.db.models.groups.automations import WorkspaceAutomationModel
    from marvin.db.models.groups.incoming_webhooks import WorkspaceIncomingWebhookModel
    from marvin.db.models.groups.webhooks import GroupWebhooksModel
    from marvin.db.models.platform.collections import Collections
    from marvin.db.models.platform.scheduled_tasks import ScheduledTaskModel

    sources = {
        "workflows": WorkspaceAutomationModel,
        "incoming_webhooks": WorkspaceIncomingWebhookModel,
        "outgoing_webhooks": GroupWebhooksModel,
        "scheduled_tasks": ScheduledTaskModel,
        "collections": Collections,
    }
    for kind, model in sources.items():
        enabled = model.enabled if hasattr(model, "enabled") else sa.null()
        yield sa.select(
            sa.literal(kind).label("kind"), model.id.label("id"), sa.func.coalesce(model.name, "").label("name"), enabled.label("enabled")
        ).where(model.group_id == group_id, model.source_integration_id == integration_id)


def installed_items(session, group_id, integration_id) -> dict[str, list[FootprintItem]]:
    """Every row this integration installed in the workspace, by kind: one query."""
    union = sa.union_all(*_selects(group_id, integration_id)).subquery()
    rows = session.execute(sa.select(union).order_by(union.c.kind, sa.func.lower(union.c.name), union.c.name)).all()
    found: dict[str, list[FootprintItem]] = {kind: [] for kind in KINDS}
    for kind, id_, name, enabled in rows:
        found[kind].append(FootprintItem(id=id_, name=name, enabled=None if enabled is None else bool(enabled)))
    return found


def playbooks_of(session, group_id, integration_id) -> list[FootprintItem]:
    """The Playbooks this integration shipped and the workspace added (``enabled``: published, so agents can use it), by name.
    One whose integration was removed counts for the same provider's connection added again (``Playbooks`` page: same rule)."""
    from marvin.db.models.groups.integrations import IntegrationModel
    from marvin.services.playbooks import PLAYBOOK_STATUS, all_playbooks
    from marvin.services.playbooks.blueprint import PROVENANCE_KEY

    live = {str(i): provider for i, provider in session.query(IntegrationModel.id, IntegrationModel.provider).filter_by(group_id=group_id)}
    here = str(integration_id)
    found = []
    for row in all_playbooks(session, group_id):
        by = (row.metadata_json or {}).get(PROVENANCE_KEY) or {}
        owner = str(by.get("integrationId") or "")
        if owner == here or (owner not in live and by.get("source") and by.get("source") == live.get(here)):
            found.append(FootprintItem(id=row.id, name=row.title or row.slug, enabled=row.status == PLAYBOOK_STATUS))
    return found


def field_changes(session, group_id, integration_id, provider: str, blueprints: list[Blueprint] | None = None) -> list[FieldChange]:
    """The entry types this provider's ``entry_fields`` blueprints have fully applied to (see the module note)."""
    if blueprints is None:
        blueprints = list_blueprints(kind="entry_fields", source=provider)
    changes: dict[str, FieldChange] = {}
    strongest: dict[str, int] = {}
    for blueprint in blueprints:
        if blueprint.kind != "entry_fields":
            continue
        try:
            params = resolve_parameters(session, group_id, blueprint, None)
        except BlueprintParameterError:
            continue  # a parameter with no default and nothing chosen: can't tell which type it means
        entry_type = _fields_target(session, group_id, blueprint, params)
        if entry_type is None or not _nothing_to_do(entry_type, blueprint, params):
            continue
        payload = blueprint.payload or {}
        declared_fields = substitute(payload.get("fields") or [], params)
        verb = _VERBS[2] if declared_fields else _VERBS[1] if payload.get("relax") else _VERBS[0]
        # One type can be touched by several blueprints; say it once, with the strongest verb.
        if entry_type.slug not in strongest or _VERBS.index(verb) > strongest[entry_type.slug]:
            strongest[entry_type.slug] = _VERBS.index(verb)
            changes[entry_type.slug] = FieldChange(entry_type.slug, entry_type.name, f"{verb} {entry_type.name}")
    return sorted(changes.values(), key=lambda c: c.entry_type_name.lower())
