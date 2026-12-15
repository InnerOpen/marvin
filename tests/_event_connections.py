"""Fixtures and helpers that several test modules share, first written for ``test_event_connections``."""

import uuid
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from marvin.app import app
from marvin.core.dependencies import get_current_user
from marvin.db.models.users.roles import PlatformRole, WorkspaceRole
from marvin.services.event_bus_service.event_types import EventTypes, WebhookMode

WS = "/api/platform/event-types"
ADMIN = "/api/admin/event-types"


# ── fixtures ─────────────────────────────────────────────────────────────────


def _add(db, model, **kw):
    try:
        row = model(session=db, **kw)  # auto_init models
    except TypeError:  # plain declarative ones take no session
        row = model(**kw)
    db.add(row)
    db.commit()
    return row


def _purge(db, gid):
    from marvin.db.models.groups import Groups
    from marvin.db.models.groups.automations import WorkspaceAutomationModel
    from marvin.db.models.groups.email_event_subscriptions import EmailEventSubscriptionModel
    from marvin.db.models.groups.email_templates import EmailTemplateModel
    from marvin.db.models.groups.incoming_webhooks import WorkspaceIncomingWebhookModel
    from marvin.db.models.groups.integration_event_subscriptions import IntegrationEventSubscriptionModel
    from marvin.db.models.groups.integrations import IntegrationModel
    from marvin.db.models.groups.webhook_event_subscriptions import WebhookEventSubscriptionModel
    from marvin.db.models.groups.webhooks import GroupWebhooksModel
    from marvin.db.models.platform import Assets, Collections, Entries, EntryCollections, EntryTypes, Resources
    from marvin.db.models.platform.scheduled_tasks import ScheduledTaskModel
    from marvin.db.models.platform.site_rebuild_requests import SiteRebuildRequestModel
    from marvin.db.models.users.users import Users
    from marvin.services.group.group_purge import purge_group_dependents

    db.rollback()
    hooks = sa.select(GroupWebhooksModel.id).where(GroupWebhooksModel.group_id == gid)
    db.execute(sa.delete(WebhookEventSubscriptionModel).where(WebhookEventSubscriptionModel.webhook_id.in_(hooks)))
    collections = sa.select(Collections.id).where(Collections.group_id == gid)
    db.execute(sa.delete(EntryCollections).where(EntryCollections.collection_id.in_(collections)))
    for model in (
        EmailEventSubscriptionModel,
        IntegrationEventSubscriptionModel,
        WorkspaceAutomationModel,
        ScheduledTaskModel,
        WorkspaceIncomingWebhookModel,
        EmailTemplateModel,
        Collections,
        Entries,
        EntryTypes,
        IntegrationModel,
        Assets,
        Resources,
    ):
        db.execute(sa.delete(model).where(model.group_id == gid))
    purge_group_dependents(db, gid)
    db.execute(sa.delete(SiteRebuildRequestModel).where(SiteRebuildRequestModel.group_id == gid))
    db.execute(sa.delete(Users).where(Users.group_id == gid))
    db.execute(sa.delete(Groups).where(Groups.id == gid))
    db.commit()


@pytest.fixture
def world(db_session):
    """Two workspaces, A and B, each with one user."""
    from marvin.db.models.groups import Groups
    from marvin.db.models.users.users import Users

    tag = uuid.uuid4().hex[:8]
    ga, gb, ua, ub = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    for gid, uid, key in ((ga, ua, "a"), (gb, ub, "b")):
        group = Groups(session=db_session, name=f"evc-{tag}-{key}", slug=f"evc-{tag}-{key}")
        group.id = gid
        db_session.add(group)
        db_session.flush()
        db_session.execute(
            Users.__table__.insert().values(
                id=uid,
                group_id=gid,
                username=f"evc-{tag}-{key}",
                email=f"evc-{tag}-{key}@t.test",
                full_name="Events Person",
                password="x",
                is_superuser=False,
                platform_role="NONE",
                auth_method="MARVIN",
            )
        )
    db_session.commit()
    yield SimpleNamespace(a=ga, b=gb, ua=ua, ub=ub, tag=tag)
    app.dependency_overrides.pop(get_current_user, None)
    for gid in (ga, gb):
        _purge(db_session, gid)


def _caller(world, role, platform_role=PlatformRole.NONE):
    from marvin.db.models.users.roles import workspace_role_has_higher_or_equal_privilege

    def role_in(group_id):
        return role if str(group_id) == str(world.a) else None

    return SimpleNamespace(
        id=world.ua,
        group_id=world.a,
        active_group_id=world.a,
        admin=False,
        is_superuser=False,
        username=f"evc-{world.tag}-a",
        full_name="Events Person",
        email=f"evc-{world.tag}-a@t.test",
        platform_role=platform_role,
        workspace_memberships=[SimpleNamespace(group_id=world.a, workspace_role=role)] if role else [],
        get_workspace_role=role_in,
        has_workspace_role=lambda group_id, required: role_in(group_id) is not None
        and workspace_role_has_higher_or_equal_privilege(role_in(group_id), required),
    )


def _client(world, role=WorkspaceRole.OWNER, platform_role=PlatformRole.NONE) -> TestClient:
    user = _caller(world, role, platform_role)
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)


# ── row makers ───────────────────────────────────────────────────────────────


def integration(db, gid, name="Acme", provider="acme", enabled=True):
    from marvin.db.models.groups.integrations import IntegrationModel

    return _add(
        db, IntegrationModel, group_id=gid, provider=provider, name=name, slug=f"{provider}-{uuid.uuid4().hex[:6]}", enabled=enabled, config={}
    )


def isub(db, gid, integ, event, action="notify", enabled=True, source=None):
    from marvin.db.models.groups.integration_event_subscriptions import IntegrationEventSubscriptionModel

    return _add(
        db,
        IntegrationEventSubscriptionModel,
        group_id=gid,
        integration_id=integ.id,
        event_type=event,
        action=action,
        enabled=enabled,
        source_integration_id=source.id if source else None,
        source_blueprint="acme-announce" if source else None,
    )


def template(db, gid, name="Note", template_type="custom", enabled=True):
    from marvin.db.models.groups.email_templates import EmailTemplateModel

    return _add(db, EmailTemplateModel, group_id=gid, name=name, template_type=template_type, subject="Hi", body_markdown="Hi", enabled=enabled)


def esub(db, gid, tmpl, event, enabled=True, recipient_type="admins"):
    from marvin.db.models.groups.email_event_subscriptions import EmailEventSubscriptionModel

    return _add(
        db,
        EmailEventSubscriptionModel,
        group_id=gid,
        template_id=tmpl.id,
        event_type=event,
        recipient_type=recipient_type,
        recipient_email="secret-person@t.test" if recipient_type == "specific" else None,
        enabled=enabled,
    )


def webhook(db, gid, name, events, mode=WebhookMode.event_driven, enabled=True):
    from marvin.db.models.groups.webhooks import GroupWebhooksModel

    return _add(
        db,
        GroupWebhooksModel,
        group_id=gid,
        name=name,
        url="https://hooks.example.test/very-secret-token",
        webhook_type=mode,
        enabled=enabled,
        subscribed_events=events,
    )


def workflow(db, gid, name, trigger=None, actions=(), enabled=True, source=None, on_failure=None, target=None):
    from marvin.db.models.groups.automations import WorkspaceAutomationModel

    definition = {"actions": list(actions)}
    if trigger is not None:
        definition["trigger"] = trigger
    if target is not None:
        definition["target"] = target
    if on_failure is not None:
        definition["on_failure"] = on_failure
    return _add(
        db,
        WorkspaceAutomationModel,
        group_id=gid,
        name=name,
        slug=f"{name.lower().replace(' ', '-')}-{uuid.uuid4().hex[:4]}",
        enabled=enabled,
        definition=definition,
        source_integration_id=source.id if source else None,
        source_blueprint="acme-flow" if source else None,
    )


def _event(event_type: str):
    return SimpleNamespace(event_type=EventTypes[event_type], document_data=None, reaction_depth=0)


def _data(reactions, kind=None):
    return [r for r in reactions if r.kind != "builtin" and (kind is None or r.kind == kind)]


def _emails_sent(gid, event_type):
    """What EmailEventListener would send: its subscribers, minus what publish_to_subscribers skips — plus, for Marvin's
    own email that carries a live link (the invitation), what its sender sends (EmailService.send_invitation)."""
    from marvin.db.db_setup import session_context
    from marvin.db.models.groups.email_templates import EmailTemplateModel
    from marvin.services.email.system_email_events import SENT_DIRECTLY, get_template_type_for_event, system_email_route
    from marvin.services.event_bus_service.event_bus_listener import EmailEventListener

    out = set()
    with session_context() as session:
        subs = list(EmailEventListener(gid).get_subscribers(_event(event_type)))
        if get_template_type_for_event(event_type) in SENT_DIRECTLY:
            subs += system_email_route(session, gid, event_type) or []
        for sub in subs:
            tmpl = session.get(EmailTemplateModel, sub.template_id)
            if tmpl is None or not tmpl.enabled or (tmpl.group_id is not None and str(tmpl.group_id) != str(sub.group_id or gid)):
                continue
            out.add(sub.id if sub.id is not None else tmpl.id)  # a system template's virtual subscription: the template
    return out


@contextmanager
def _system_template(db, template_type="invitation"):
    """The one system template of a type (made here when the database has none)."""
    from marvin.db.models.groups.email_templates import EmailTemplateModel

    existing = db.query(EmailTemplateModel).filter(EmailTemplateModel.group_id.is_(None), EmailTemplateModel.template_type == template_type).all()
    if len(existing) > 1:
        pytest.skip(f"more than one system {template_type} template")
    made = not existing
    tmpl = existing[0] if existing else template(db, None, f"{template_type} (system)", template_type=template_type)
    was = tmpl.enabled
    try:
        yield tmpl
    finally:
        db.rollback()
        if made:
            db.delete(db.get(EmailTemplateModel, tmpl.id))
        else:
            db.get(EmailTemplateModel, tmpl.id).enabled = was
        db.commit()


# ── recent, audited, chain ──────────────────────────────────────────────────


def _log(db, gid, event_type, minutes_ago, title):
    from marvin.db.models.platform.event_log import EventLogModel

    db.add(
        EventLogModel(
            id=uuid.uuid4(),
            event_id=uuid.uuid4(),
            event_type=event_type,
            occurred_at=datetime.now(UTC) - timedelta(minutes=minutes_ago),
            workspace_id=gid,
            integration_id="test",
            event_data={},
            message_title=title,
        )
    )
    db.commit()
