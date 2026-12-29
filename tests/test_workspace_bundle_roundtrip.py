"""A workspace export restored into an empty workspace keeps every column of every exported object.

The source workspace is filled with a non-default value in each column, exported, removed, and imported. A column
must either survive or be named in ``NOT_CARRIED`` with the reason, so a new column fails here until classified.
"""

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa

from marvin.db.models import SqlAlchemyBase
from marvin.db.models.groups import Groups
from marvin.db.models.groups.agents import WorkspaceAgentModel
from marvin.db.models.groups.ai_providers import AIModelModel, AIProviderModel
from marvin.db.models.groups.ai_settings import WorkspaceAISettingsModel
from marvin.db.models.groups.automations import WorkspaceAutomationModel
from marvin.db.models.groups.email_event_subscriptions import EmailEventSubscriptionModel
from marvin.db.models.groups.email_templates import EmailTemplateModel
from marvin.db.models.groups.incoming_webhooks import WorkspaceIncomingWebhookModel
from marvin.db.models.groups.integration_event_subscriptions import IntegrationEventSubscriptionModel
from marvin.db.models.groups.integrations import IntegrationModel
from marvin.db.models.groups.mcp_servers import WorkspaceMcpServerModel
from marvin.db.models.groups.packages import WorkspacePackageModel
from marvin.db.models.groups.preferences import GroupPreferencesModel
from marvin.db.models.groups.smtp_profiles import WorkspaceSMTPProfileModel
from marvin.db.models.groups.variables import WorkspaceVariable
from marvin.db.models.groups.webhooks import GroupWebhooksModel, Method
from marvin.db.models.platform import Assets, Collections, Entries, EntryAssets, EntryCollections, EntryResources, EntryTypes, Resources, Tags
from marvin.db.models.platform.forms import Forms
from marvin.db.models.platform.scheduled_tasks import ScheduledTaskModel
from marvin.db.models.users.users import Users
from marvin.repos.all_repositories import get_repositories
from marvin.repos.seed.workspace_exporter import WorkspaceExporter
from marvin.repos.seed.workspace_seed_loader import WorkspaceSeedLoader
from marvin.services.event_bus_service.event_types import WebhookMode

SERVER = {"id", "group_id", "created_at", "update_at"}
NEW_ID = "points at a row that gets a new id; the link itself is checked separately"
USER = "a user of the source install"
RUNTIME = "run history, not configuration"
INTEGRATION_ID = "the id of the integration that installed the row; not remapped"

#: model -> (columns that identify a row, {column: why a restore does not carry it})
EXPECTED = {
    Collections: (("slug",), {"is_system": "Marvin seeds system collections itself", "source_integration_id": INTEGRATION_ID}),
    EntryTypes: (("slug",), {"is_system": "system types belong to the install"}),
    Tags: (("slug",), {}),
    Entries: (
        ("slug",),
        {"entry_type_id": NEW_ID, "created_by": USER, "suggestion_json": "a pending AI proposal", "scheduled_publish_blocked": RUNTIME},
    ),
    Assets: (
        ("slug",),
        {
            "uploaded_by": USER,
            "trashed_by": USER,
            "public_url": "computed from the storage key",
            "suggestion_json": "a pending AI proposal",
            "file_path": "a path on the source install's disk",
            "source_asset_id": NEW_ID,
        },
    ),
    Resources: (("slug",), {"created_by": USER, "trashed_by": USER, "suggestion_json": "a pending AI proposal"}),
    IntegrationModel: (("slug",), dict.fromkeys(("state", "status", "last_checked_at", "last_error", "last_success_at"), RUNTIME)),
    AIProviderModel: (("slug",), {}),
    AIModelModel: (("model_id",), {"provider_id": NEW_ID}),
    WorkspaceMcpServerModel: (("slug",), {"created_by": USER}),
    WorkspaceSMTPProfileModel: (("name",), {}),
    GroupWebhooksModel: (("url",), {"source_integration_id": INTEGRATION_ID}),
    WorkspaceAgentModel: (("slug",), {"created_by": USER, "character": "repointed at the restored assets; checked separately"}),
    WorkspaceIncomingWebhookModel: (
        ("slug",),
        {
            "source_integration_id": INTEGRATION_ID,
            "received_count": RUNTIME,
            "last_received_at": RUNTIME,
            "refused_count": RUNTIME,
            "last_refused_at": RUNTIME,
            "last_refused_reason": RUNTIME,
        },
    ),
    WorkspaceAutomationModel: (("slug",), {"created_by": USER, "source_integration_id": INTEGRATION_ID}),
    ScheduledTaskModel: (
        ("slug",),
        {
            "last_run_at": RUNTIME,
            "next_run_at": "computed from the schedule",
            "last_status": RUNTIME,
            "last_duration_ms": RUNTIME,
            "failure_count": RUNTIME,
            "source_integration_id": INTEGRATION_ID,
        },
    ),
    Forms: (("slug",), {"submissions_count": RUNTIME, "last_submission_at": RUNTIME}),
    EmailTemplateModel: (("template_type",), {}),
    EmailEventSubscriptionModel: (("event_type",), {"template_id": NEW_ID}),
    IntegrationEventSubscriptionModel: (("event_type",), {"integration_id": NEW_ID, "source_integration_id": INTEGRATION_ID}),
    WorkspaceAISettingsModel: (
        (),
        {
            "bubble_lines_updated_at": RUNTIME,
            "bubble_lines_warning": RUNTIME,
            "assistant_character": "repointed at the restored assets; checked separately",
        },
    ),
    GroupPreferencesModel: (
        (),
        {
            "trash_reminded_on": RUNTIME,
            "notifications_status_json": RUNTIME,
            "notifications_json": "its routes name integrations by id",
            # Who can open a workspace's backups is its owner's setting: an imported bundle (anyone's) must not add a recipient.
            "backup_encryption_json": "the owner's own setting, never set by an imported bundle",
        },
    ),
    WorkspacePackageModel: (("slug",), {"created_by": USER}),
    WorkspaceVariable: (("slug",), {}),
}

LINKS = {
    EntryCollections: ("sort_order", "role", "metadata_json"),
    EntryAssets: ("position", "role", "metadata_json"),
    EntryResources: ("position", "role", "metadata_json"),
}

PAST = datetime(2025, 3, 4, 5, 6, 7, tzinfo=UTC)
SCHEMA = {"fields": [{"key": "image", "type": "asset", "label": "Image"}, {"key": "medium", "type": "text", "label": "Medium"}]}


def _workspace(session, label: str) -> uuid.UUID:
    gid = uuid.uuid4()
    group = Groups(session=session, name=f"{label}-{gid.hex[:8]}", slug=f"{label}-{gid.hex[:8]}")
    group.id = gid
    session.add(group)
    session.flush()
    session.add(GroupPreferencesModel(session=session, group_id=gid))
    session.commit()
    return gid


def _insert(session, table, /, **values) -> uuid.UUID:
    """A row with exactly these column values (no model constructor to reshape them)."""
    values.setdefault("id", uuid.uuid4())
    session.execute(sa.insert(table).values(**values))
    return values["id"]


def _purge(session, gid) -> None:
    """Every row of the workspace, children first (junction rows go with their parents)."""
    session.rollback()
    for table in reversed(SqlAlchemyBase.metadata.sorted_tables):
        if "group_id" in table.c and table.name != "users":
            session.execute(table.delete().where(table.c.group_id == gid))
    session.query(Groups).filter(Groups.id == gid).delete()
    session.commit()


@pytest.fixture
def people(db_session):
    uid = uuid.uuid4()
    marker = uid.hex[:8]
    _insert(
        db_session, Users, id=uid, username=f"rt-{marker}", email=f"rt-{marker}@x.test", full_name="RT", password="x",
        auth_method="MARVIN", platform_role="SUPER_ADMIN", is_superuser=False, admin=True,
    )  # fmt: skip
    db_session.commit()
    made: list[uuid.UUID] = []
    yield uid, made
    for gid in made:
        _purge(db_session, gid)
    db_session.query(Users).filter(Users.id == uid).delete()
    db_session.commit()


def _fill(session, gid, uid) -> None:
    repos = get_repositories(session, group_id=gid)
    mine = {"group_id": gid}
    soon = datetime.now(UTC) + timedelta(days=30)

    _insert(
        session, Collections, **mine, name="Shelf", slug="shelf", description="d", sort_order=3, icon="i", color="#111111",
        is_smart=True, smart_rules={"mime_types": ["image/png"]}, target_type="asset", is_public=False, in_sidebar=False,
        metadata_json={"m": 1}, source_blueprint="bp", source_package="pkg",
    )  # fmt: skip
    hand = _insert(session, Collections, **mine, name="Hand", slug="hand", sort_order=1)
    _insert(session, Tags, **mine, name="Blue", slug="blue", color="#0000ff")

    etype = repos.entry_types.create(
        {
            "name": "Art",
            "slug": "art",
            "icon": "i",
            "color": "#222222",
            "description": "d",
            "sort_order": 2,
            "is_rendered": True,
            "schema_json": SCHEMA,
            "rendering_json": {"renderer": "article", "config": {"wide": True}},
            "capabilities_json": {"publishable": False, "listed": False},
            "recipe_json": {"instructions": "Write it plainly"},
            "templates_json": [{"slug": "plain", "name": "Plain", "picture_preset": "square", "asset_field": "image"}],
            "picture_presets_json": [{"slug": "square", "name": "Square", "steps": [{"op": "crop", "aspect": "1:1"}]}],
            "page_url_pattern": "/art/{slug}",
        }
    )

    asset = _insert(
        session, Assets, **mine, slug="pic", name="Pic", original_filename="p.png", filename="p", extension="png",
        file_path="/srv/p.png", file_size=7, mime_type="image/png", asset_type="image", checksum="c1", width=4, height=3,
        orientation=90, storage_provider="local", storage_key=f"rt/{gid.hex}/p.png", alt_text="a",
        description="d", metadata_json={"m": 1}, uploaded_by=uid, trashed_at=PAST, trashed_by=uid, scope="ask",
        origin="generated",
    )  # fmt: skip
    _insert(
        session, Assets, **mine, slug="face", name="Face", original_filename="f.png", filename="f", extension="png",
        file_size=7, mime_type="image/png", asset_type="image", checksum="c2", storage_provider="local",
        storage_key=f"rt/{gid.hex}/f.png", uploaded_by=uid, source_asset_id=asset,
    )  # fmt: skip
    resource = _insert(
        session, Resources, **mine, slug="res", name="Res", resource_type="tool", description="d", url="https://x.test",
        external_id="e1", metadata_json={"m": 1}, created_by=uid, trashed_at=PAST, trashed_by=uid,
    )  # fmt: skip

    entry = {**mine, "entry_type_id": etype.id, "created_by": uid}
    shown = _insert(
        session, Entries, **entry, title="Shown", slug="shown", summary="s", description="d", data_json={"medium": "oil"},
        status="published", published_at=PAST, expire_at=soon, metadata_json={"m": 1},
    )  # fmt: skip
    _insert(session, Entries, **entry, title="Waiting", slug="waiting", status="draft", publish_at=soon, data_json={})
    _insert(session, EntryCollections, entry_id=shown, collection_id=hand, sort_order=4, role="featured", metadata_json={"badge": 1})
    _insert(session, EntryAssets, entry_id=shown, asset_id=asset, position=2, role="hero", metadata_json={"c": 1})
    _insert(session, EntryResources, entry_id=shown, resource_id=resource, position=1, role="used", metadata_json={"c": 2})

    integration = _insert(
        session, IntegrationModel, **mine, provider="p", name="Int", slug="int", enabled=False, config={"a": 1},
        secret_ref="INT_KEY", error_overrides={"x": "ignore"},
    )  # fmt: skip
    provider = _insert(
        session, AIProviderModel, **mine, name="Prov", slug="prov", provider_type="openai", secret_ref="AI_KEY",
        base_url="https://ai.test", enabled=False, is_default=True, metadata_json={"m": 1},
    )  # fmt: skip
    _insert(
        session, AIModelModel, **mine, provider_id=provider, name="M", model_id="m-1", is_default=True, context_window=10,
        max_output_tokens=5, supports_vision=True, supports_tools=True, enabled=False,
    )  # fmt: skip
    _insert(
        session, WorkspaceMcpServerModel, **mine, name="Mcp", slug="mcp", transport="sse", url="https://mcp.test",
        secret_ref="MCP_KEY", enabled=True, allowed_tools=["a"], created_by=uid,
    )  # fmt: skip
    _insert(
        session, WorkspaceSMTPProfileModel, **mine, name="Mail", host="smtp.test", port=2525, username="u",
        secret_ref="SMTP_KEY", from_name="F", from_email="f@x.test", auth_strategy="SSL", is_active=True,
    )  # fmt: skip
    _insert(
        session, GroupWebhooksModel, **mine, enabled=True, name="Out", url="https://out.example.test/h", method=Method.GET,
        webhook_type=WebhookMode.event_driven, scheduled_time=PAST, headers_json={"A": "b"}, custom_payload={"p": 1},
        source_blueprint="bp",
    )  # fmt: skip

    face = session.query(Assets).filter_by(group_id=gid, slug="face").one()
    character = {"states": {"idle": "http://old/f.png"}, "files": [{"name": "idle.png", "assetId": str(face.id), "url": "http://old/f.png"}]}
    _insert(
        session, WorkspaceAgentModel, **mine, slug="helper", name="Helper", description="d", kind="operator",
        system_prompt="s", model_override="m-1", tool_allowlist=["search"], default_register="playful", min_role=3,
        sources=["chat"], enabled=False, allow_writes=True, tool_policy={"search": "ask"}, icon="i", suggestions=["go"],
        handoff_hint="h", character=character, persona_prompt="p", bubble_lines={"greetings": ["hi"]},
        bubble_lines_source="edited", mood={"enabled": True}, playbooks={"names": ["voice"], "always": []},
        check_work=True, created_by=uid,
    )  # fmt: skip
    _insert(
        session,
        WorkspaceIncomingWebhookModel,
        **mine,
        name="In",
        slug="in",
        description="d",
        enabled=True,
        token=f"tok-{gid.hex}",
        signing_secret_ref="HOOK_SIGNING_REF",
        signature_header="X-Sig",
        signature_scheme="hmac_sha256",
        signature_url="https://in.example.test/hook",
        signature_config={"a": 1},
        verification_scheme="meta_challenge",
        verification_config={"b": 2},
        verify_token_ref="HOOK_VERIFY_REF",
        source_blueprint="bp",
        source_package="pkg",
    )
    _insert(
        session, WorkspaceAutomationModel, **mine, name="Flow", slug="flow", enabled=True, body={"actions": []},
        trigger_type="incoming_webhook", trigger_event="incoming_webhook", trigger_ref="in", trigger_config={"c": 1}, created_by=uid,
        agent_draft=True, source_recipe="recipe", source_recipe_version="1", source_definition_hash="hash",
        source_blueprint="bp", source_package="pkg",
    )  # fmt: skip
    _insert(
        session, ScheduledTaskModel, **mine, name="Every hour", slug="hourly", description="d", enabled=False,
        schedule_type="interval", schedule_config={"interval_seconds": 3600}, task_type="t", task_config={"a": 1},
        retry_policy={"r": 1}, source_blueprint="bp", source_package="pkg",
    )  # fmt: skip
    for slug, kind, config in (
        ("nightly", "cron", {"cron_expression": "0 3 * * *"}),
        ("later", "once", {"run_at": soon.isoformat()}),
        ("gone", "once", {"run_at": PAST.isoformat()}),
    ):
        _insert(
            session, ScheduledTaskModel, **mine, name=slug, slug=slug, enabled=True, schedule_type=kind,
            schedule_config=config, task_type="t", task_config={},
        )  # fmt: skip
    _insert(
        session, Forms, **mine, slug="form", name="Form", description="d", schema_json={"f": 1}, settings_json={"s": 1},
        metadata_json={"m": 1}, status="published",
    )  # fmt: skip
    template = _insert(
        session, EmailTemplateModel, **mine, template_type="welcome", name="W", description="d", subject="s",
        body_markdown="b", custom_html="<p>h</p>", available_variables=["a"], enabled=False,
    )  # fmt: skip
    _insert(
        session, EmailEventSubscriptionModel, **mine, template_id=template, event_type="entry_published",
        recipient_type="static", recipient_field="email", recipient_email="r@x.test", enabled=False,
    )  # fmt: skip
    _insert(
        session, IntegrationEventSubscriptionModel, **mine, integration_id=integration, event_type="entry_published",
        action="post", args={"a": 1}, enabled=False, source_blueprint="bp",
    )  # fmt: skip
    _insert(
        session, WorkspaceAISettingsModel, **mine, enabled=False, credential_mode="own", provider="openai", model="m-1",
        secret_ref="AI_KEY", approval_mode="allow-automatic-update", invocation_sources=["chat"], operation_overrides={"a": 1},
        budget_config={"b": 1}, logging_config={"l": 1}, moderation_config={"m": 1}, media_presets={"p": 1},
        external_mcp_enabled=True, assistant_name="Bo", assistant_icon="i", assistant_character=character,
        persona_prompt="p", bubble_lines={"greetings": ["hi"]}, bubble_lines_source="edited", mood_enabled=True,
        mood={"enabled": True}, default_register="playful", tones=[{"slug": "dry", "name": "dry", "instructions": "Be dry", "persona": "frame"}],
        hidden_tones=["playful"], agent_tool_policies={"external": {"search": "ask"}}, system_playbooks_off=["x"],
    )  # fmt: skip
    session.execute(
        sa.update(GroupPreferencesModel)
        .where(GroupPreferencesModel.group_id == gid)
        .values(
            private_group=False, first_day_of_week=1, site_title="T", site_tagline="g", site_description="d",
            site_canonical_url="https://s.test", site_logo="l", site_favicon="f", site_locale="fr-FR",
            site_timezone="Europe/Paris", site_contact_email="c@x.test", site_auto_rebuild=False,
            scheduled_publish_requires_approval=True, integration_alert_reminder_hours=6, workflow_max_steps=9,
            approval_expires_hours=5, paid_approvals_per_day=2, trash_auto_empty_days=11, site_social_json={"x": "y"},
            site_metadata_json={"m": 1}, email_branding_json={"color": "#000000"},
            submission_protection_json={"mode": "block", "blocked_emails": ["a@x.test"]},
            audit_overrides_json={"entry_created": False}, custom_events_json=[{"name": "shop.sold", "label": "Sold"}],
        )
    )  # fmt: skip
    _insert(
        session, WorkspacePackageModel, **mine, slug="pkg", name="Pkg", description="d", version="2", manifest={"views": []},
        sidebar="top", created_by=uid,
    )  # fmt: skip
    _insert(session, WorkspaceVariable, **mine, name="V", slug="v", description="d", value="val")
    session.commit()


def _rows(session, model, gid) -> dict:
    keys, _ = EXPECTED[model]
    columns = [c.key for c in sa.inspect(model).column_attrs]
    rows = session.query(model).filter(model.group_id == gid).all()
    return {tuple(str(getattr(r, k)) for k in keys): {c: getattr(r, c) for c in columns} for r in rows}


def _links(session, model, gid) -> list:
    target = {EntryCollections: (Collections, "collection_id"), EntryAssets: (Assets, "asset_id"), EntryResources: (Resources, "resource_id")}
    other, fk = target[model]
    query = (
        session.query(Entries.slug, other.slug, *(getattr(model, c) for c in LINKS[model]))
        .join(model, model.entry_id == Entries.id)
        .join(other, other.id == getattr(model, fk))
        .filter(Entries.group_id == gid)
    )
    return sorted((tuple(r) for r in query.all()), key=repr)


def _default(model, column: str):
    default = sa.inspect(model).column_attrs[column].columns[0].default
    return default.arg if default is not None and default.is_scalar else None


def _restore(session, people, overwrite=False):
    """Fill a workspace, export it, remove it and import the export into an empty one."""
    uid, made = people
    source = _workspace(session, "rt-source")
    made.append(source)
    _fill(session, source, uid)
    session.expire_all()
    before = {model: _rows(session, model, source) for model in EXPECTED}
    links = {model: _links(session, model, source) for model in LINKS}
    data = json.loads(json.dumps(WorkspaceExporter(get_repositories(session, group_id=source)).export_workspace()))
    _purge(session, source)

    target = _workspace(session, "rt-target")
    made.append(target)
    results = WorkspaceSeedLoader(get_repositories(session, group_id=None))._load_data(data, target_group_id=str(target), overwrite=overwrite)
    session.rollback()  # what the import did not commit is gone, as it is when a request's session closes
    session.expire_all()
    return target, before, links, results, data


def test_a_restore_keeps_every_column_it_is_meant_to(db_session, people):
    target, before, links, results, _ = _restore(db_session, people)

    assert results["errors"] == 0
    problems = []
    for model, (_, not_carried) in EXPECTED.items():
        columns = [c.key for c in sa.inspect(model).column_attrs if c.key not in SERVER and c.key not in not_carried]
        after = _rows(db_session, model, target)
        for column in columns:
            if all(row[column] in (None, _default(model, column)) for row in before[model].values()):
                problems.append(f"{model.__name__}.{column}: give the source a non-default value, or name it in EXPECTED")
        for key, row in before[model].items():
            if key not in after:
                problems.append(f"{model.__name__} {key}: not restored")
                continue
            problems += [f"{model.__name__} {key}.{c}: {row[c]!r} -> {after[key][c]!r}" for c in columns if row[c] != after[key][c]]
    for model in LINKS:
        if (restored := _links(db_session, model, target)) != links[model]:
            problems.append(f"{model.__name__}: {links[model]} -> {restored}")
    assert not problems, "\n".join(problems)


def test_restored_links_and_characters_point_at_the_restored_rows(db_session, people):
    target, *_ = _restore(db_session, people)

    assets = {a.slug: a for a in db_session.query(Assets).filter(Assets.group_id == target)}
    assert assets["face"].source_asset_id == assets["pic"].id
    agent = db_session.query(WorkspaceAgentModel).filter_by(group_id=target).one()
    settings = db_session.query(WorkspaceAISettingsModel).filter_by(group_id=target).one()
    for character in (agent.character, settings.assistant_character):
        [file] = character["files"]
        assert file["assetId"] == str(assets["face"].id)
        assert character["states"] == {"idle": file["url"]}
        assert file["url"] != "http://old/f.png"


def test_restored_scheduled_tasks_are_due_again(db_session, people):
    target, *_ = _restore(db_session, people)

    due = {t.slug: t.next_run_at for t in db_session.query(ScheduledTaskModel).filter_by(group_id=target)}
    assert due["hourly"] is not None and due["nightly"] is not None and due["later"] is not None
    assert due["gone"] is None  # a one-off whose time has passed is not run again


def test_importing_without_overwrite_leaves_existing_agents_and_settings_alone(db_session, people):
    target, _, _, _, data = _restore(db_session, people)
    agent = db_session.query(WorkspaceAgentModel).filter_by(group_id=target).one()
    agent.name = "Renamed here"
    prefs = db_session.query(GroupPreferencesModel).filter_by(group_id=target).one()
    prefs.submission_protection_json = {"mode": "off"}
    db_session.commit()

    WorkspaceSeedLoader(get_repositories(db_session, group_id=None))._load_data(data, target_group_id=str(target))
    db_session.expire_all()

    assert db_session.query(WorkspaceAgentModel).filter_by(group_id=target).one().name == "Renamed here"
    assert db_session.query(GroupPreferencesModel).filter_by(group_id=target).one().submission_protection_json == {"mode": "off"}


def test_agents_are_saved_when_they_are_the_last_thing_in_a_bundle(db_session, people):
    target = _workspace(db_session, "rt-agents")
    people[1].append(target)

    loader = WorkspaceSeedLoader(get_repositories(db_session, group_id=None))
    results = loader._load_data({"agents": [{"slug": "helper", "name": "Helper"}]}, target_group_id=str(target))
    db_session.rollback()

    assert results["agents"] == 1
    assert db_session.query(WorkspaceAgentModel).filter_by(group_id=target).count() == 1


def test_an_older_bundle_does_not_clear_what_it_never_carried(db_session, people):
    """Overwriting from a bundle written before these keys existed keeps a hook's signature check."""
    target, _, _, _, data = _restore(db_session, people)
    old = {"incoming_webhooks": [{k: data["incoming_webhooks"][0][k] for k in ("name", "slug", "description", "enabled", "token")}]}

    WorkspaceSeedLoader(get_repositories(db_session, group_id=None))._load_data(old, target_group_id=str(target), overwrite=True)
    db_session.expire_all()

    hook = db_session.query(WorkspaceIncomingWebhookModel).filter_by(group_id=target).one()
    assert (hook.signing_secret_ref, hook.signature_scheme, hook.verify_token_ref) == ("HOOK_SIGNING_REF", "hmac_sha256", "HOOK_VERIFY_REF")
