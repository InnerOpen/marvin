"""Fixtures and helpers that several test modules share, first written for ``test_workflow_library``."""

import pytest

pytest.importorskip("marvin_integration_sdk", reason="integrations SDK not installed (optional feature)")

import base64  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402
import uuid  # noqa: E402
from types import SimpleNamespace  # noqa: E402

import httpx  # noqa: E402
from marvin_integration_sdk import INTEGRATION_REGISTRY, IntegrationProvider, ProviderAction  # noqa: E402
from marvin_integration_sdk.ai.fake import FakeAIProvider, ScriptedTransport  # noqa: E402
from PIL import Image  # noqa: E402
from pytest import fixture  # noqa: E402

from marvin.db.models.users.roles import WorkspaceRole  # noqa: E402
from marvin.db.models.users.users import Users  # noqa: E402
from marvin.db.models.users.workspace_members import WorkspaceMembers  # noqa: E402
from marvin.services.automation.context import event_context  # noqa: E402
from marvin.services.automation.engine import run_automations_for_event  # noqa: E402
from marvin.services.automation.recorder import ExecutionRecorder  # noqa: E402
from marvin.services.email import email_senders  # noqa: E402


# ── Fixture workspace ─────────────────────────────────────────────────────────
class _Buttondown(IntegrationProvider):
    slug = "buttondown"
    name = "Buttondown (fake)"
    actions = (ProviderAction(key="create_issue_email", label="Create issue email"), ProviderAction(key="subscribe", label="Subscribe"))

    def __init__(self):
        self.calls: list[tuple[str, dict]] = []

    def run_action(self, key, args, ctx):
        self.calls.append((key, dict(args)))
        if args.get("subject") == "Boom":
            raise ValueError("Buttondown is down")
        existing = args.get("email_id")
        return {
            "email_id": existing or "em_1",
            "status": "updated" if existing else "created",
            "delivery": "draft",
            "url": "https://buttondown.example/em_1",
        }


class _Apprise(IntegrationProvider):
    slug = "apprise"
    name = "Apprise (fake)"
    actions = (
        ProviderAction(
            key="notify",
            label="Send notification",
            capability="notify",
            input_schema={"type": "object", "properties": {"title": {"type": "string"}, "body": {"type": "string"}}, "required": ["body"]},
        ),
    )

    def __init__(self):
        self.calls: list[dict] = []

    def run_action(self, key, args, ctx):
        self.calls.append(dict(args))
        return {"sent": True, "targets": 1}


class _N8n(IntegrationProvider):
    slug = "n8n"
    name = "n8n (fake)"
    actions = (ProviderAction(key="trigger_workflow", label="Trigger n8n workflow"),)

    def __init__(self):
        self.calls: list[dict] = []

    def run_action(self, key, args, ctx):
        self.calls.append(dict(args))
        return {
            "ok": True,
            "status_code": 200,
            "path": args["path"],
            "response": {"created": 2},
            "execution_id": "ex_1",
            "execution_url": "https://n8n.example/ex/1",
        }


class _Images(IntegrationProvider):
    """OpenAI Images' shape (v0.3.0): paid actions, asked for approval, returning base64 pictures and the model used —
    generate makes new ones; edit changes the picture it's given (image_b64, from the step's source)."""

    slug = "openai_images"
    name = "OpenAI Images (fake)"
    actions = (
        ProviderAction(key="generate", label="Generate image", capability="image.generate", requires_approval=True),
        ProviderAction(key="edit", label="Edit an image", capability="image.edit", requires_approval=True),
    )

    def __init__(self):
        self.calls: list[dict] = []

    def run_action(self, key, args, ctx):
        self.calls.append(dict(args))
        if key == "edit":
            return {"image_b64": base64.b64encode(_picture((600, 600), color=(240, 240, 240))).decode(), "usage": {"model": "gpt-image-1"}}
        return {"images": [{"image_b64": base64.b64encode(_picture((900, 600))).decode()}], "usage": {"model": "gpt-image-1"}}


class _Social(IntegrationProvider):
    """A social network's plugin shape: one approval-gated `post` action declaring social.post (text, images, link, dry_run)."""

    actions = (
        ProviderAction(key="post", label="Post", capability="social.post", requires_approval=True),
        ProviderAction(key="comments", label="Comments", capability="social.comments"),
        ProviderAction(key="hide", label="Hide a comment", capability="social.hide"),
    )

    def __init__(self, slug):
        self.slug, self.name = slug, f"{slug} (fake)"
        self.calls: list[dict] = []
        self.hidden: list[dict] = []

    def run_action(self, key, args, ctx):
        if key == "hide":
            self.hidden.append(dict(args))
            return {"hidden": True, "network": self.slug}
        self.calls.append(dict(args))
        return {"posted": True, "post_id": f"{self.slug}-1", "url": f"https://{self.slug}.example/p/1", "network": self.slug}


def _picture(size=(1600, 1200), color=(180, 90, 40), fmt="PNG") -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, format=fmt)
    return out.getvalue()


def _field(key, type_="text", required=False):
    return {"key": key, "label": key.replace("_", " ").title(), "type": type_, "required": required}


@fixture
def ws(db_session, monkeypatch):
    """A workspace with everything the library's setup variables can name: entry types, a collection,
    the three integration connections (fake providers), outgoing webhooks and AI on (fake provider)."""
    from marvin.db.models.groups import Groups
    from marvin.db.models.groups.agents import WorkspaceAgentModel
    from marvin.db.models.groups.ai_settings import WorkspaceAISettingsModel
    from marvin.db.models.groups.integrations import IntegrationModel
    from marvin.db.models.groups.webhooks import GroupWebhooksModel, Method
    from marvin.db.models.platform import EntryTypes
    from marvin.db.models.platform.collections import Collections
    from marvin.db.models.users.users import Users
    from marvin.services.ai import factory
    from marvin.services.entries.templates import check_templates
    from marvin.services.event_bus_service.event_types import WebhookMode

    providers = {
        "buttondown": _Buttondown(),
        "apprise": _Apprise(),
        "n8n": _N8n(),
        "openai_images": _Images(),
        "bluesky": _Social("bluesky"),
        "mastodon": _Social("mastodon"),
    }
    for slug, provider in providers.items():
        monkeypatch.setitem(INTEGRATION_REGISTRY, slug, provider)
    monkeypatch.setattr("marvin.services.secrets.resolver.resolve_secret", lambda ref, gid=None: "tok")
    transport = ScriptedTransport()
    monkeypatch.setattr(factory, "get_workspace_ai_provider", lambda *a, **k: FakeAIProvider(transport))

    gid = uuid.uuid4()
    marker = gid.hex[:8]
    group = Groups(session=db_session, name=f"library-{marker}", slug=f"library-{marker}")
    group.id = gid
    db_session.add(group)
    db_session.flush()
    # A real user: run rows (triggered_by) and the event log (user_id) hold foreign keys to users.
    uid = uuid.uuid4()
    db_session.execute(
        Users.__table__.insert().values(
            id=uid, group_id=gid, username=f"u-{marker}", email=f"u-{marker}@t.test", full_name="U", password="x",
            is_superuser=False, platform_role="NONE", auth_method="MARVIN",
        )
    )  # fmt: skip

    types = {}
    specs = {
        "newsletter-issue": ([_field("body", "markdown"), _field("preview")], None, None),
        "article": ([_field("body", "markdown", required=True), _field("project")], "/articles/{slug}", None),
        "campaign": ([_field("utm_source"), _field("utm_medium")], "/campaigns/{slug}", None),
        "contact-request": ([_field("email"), _field("message", "textarea")], None, {"submittable": True}),
        "project": ([_field("stage"), _field("collaborators"), _field("cover", "asset")], None, None),
        "person": ([_field("handle"), _field("ok_to_tag", "boolean"), _field("role")], None, None),
        "rsvp": ([_field("event"), _field("email")], None, None),
        "event": ([_field("date", "date")], None, None),
    }
    for slug, (fields, pattern, caps) in specs.items():
        et = EntryTypes(session=db_session, group_id=gid, name=slug.replace("-", " ").title(), slug=slug, schema_json={"fields": fields})
        et.id = uuid.uuid4()
        et.page_url_pattern = pattern
        et.capabilities_json = caps
        if slug == "project":  # the template the picture drop zone makes its entries with
            from_photo = {"slug": "from-photo", "name": "From a photo", "fields": {"stage": "photographed"}, "tags": ["from-a-photo"]}
            et.templates_json = check_templates([{**from_photo, "assetField": "cover", "assetRole": "cover"}], et.schema_json)
        db_session.add(et)
        types[slug] = et.id
    db_session.add(Collections(session=db_session, group_id=gid, name="Featured", slug="featured"))
    # The picture drop zone: an asset collection whose rules a PNG or a PDF meets when it is uploaded (a JPEG does not),
    # and the project type's template.
    db_session.add(
        Collections(
            session=db_session, group_id=gid, name="Studio photos", slug="studio-photos", target_type="asset", is_smart=True,
            smart_rules={"mime_types": ["image/png", "application/pdf"]},
        )
    )  # fmt: skip
    for slug, provider in (
        ("newsletter", "buttondown"),
        ("alerts", "apprise"),
        ("automation-hub", "n8n"),
        ("openai-images", "openai_images"),
        ("social-bluesky", "bluesky"),
        ("social-mastodon", "mastodon"),
    ):
        db_session.add(IntegrationModel(session=db_session, group_id=gid, provider=provider, name=slug, slug=slug, enabled=True, config={}))
    webhooks = {}
    for name, url in (
        ("announce", "https://community.example/hooks/new-post"),
        ("search-index", "https://search.example/reindex"),
        ("handoff", "https://client.example/intake"),
        ("forum", "https://forum.example/posts.json"),
        ("uploads", "https://chat.example/hooks/uploads"),
    ):
        row = GroupWebhooksModel(
            session=db_session, group_id=gid, name=name, url=url, method=Method.POST, enabled=True, webhook_type=WebhookMode.workflow
        )
        db_session.add(row)
        db_session.flush()
        webhooks[name] = str(row.id)
    db_session.add(WorkspaceAISettingsModel(session=db_session, group_id=gid, enabled=True, model="fake-model", approval_mode="allow-draft-update"))
    # The agent the agent recipes name: it may save drafts on its own (Entries: author → Allow).
    db_session.add(
        WorkspaceAgentModel(
            session=db_session, group_id=gid, slug="writer", name="Writer", kind="persona", enabled=True, allow_writes=True,
            tool_policy={"entries_author": "allow"},
        )
    )  # fmt: skip
    db_session.commit()
    # The workspace's own `custom.milestone` event (Achievement cabinet starts on it).
    from marvin.schemas.group.custom_events import CustomEventDefinition
    from marvin.services.events import custom_events

    custom_events.save(
        db_session,
        gid,
        CustomEventDefinition(name="milestone", title="Milestone reached", fields=[{"key": "milestone"}, {"key": "badge"}]),
    )

    values = {
        "newsletter_entry_type": "newsletter-issue",
        "newsletter_integration": "newsletter",
        "body_field": "body",
        "preview_field": "preview",
        "entry_type": "article",
        "announcement_webhook_id": webhooks["announce"],
        "refresh_webhook_id": webhooks["search-index"],
        "handoff_webhook_id": webhooks["handoff"],
        "forum_webhook_id": webhooks["forum"],
        "discussion_url_path": "topic_url",
        "ready_status": "approved",
        "campaign_entry_type": "campaign",
        "source_field": "utm_source",
        "medium_field": "utm_medium",
        "form_entry_type": "contact-request",
        "message_field": "message",
        "notify_integration": "alerts",
        "hide_networks": ["bluesky"],
        "collection_name": "Featured",
        "n8n_integration": "automation-hub",
        "n8n_webhook_path": "editorial-tasks",
        "collection_slug": "featured",
        "interval_seconds": 3600,
        "incoming_webhook": "any",
        "upload_webhook_id": webhooks["uploads"],
        "image_context": "Photos of finished artwork",
        "credit_key": "credit",
        "license_key": "license",
        "credit_metadata_key": "image_credit",
        "voice": "a weary robot",
        "note_key": "resource_note",
        "caption_style": "warm and plain",
        "draft_entry_type": "newsletter-issue",
        "update_entry_type": "article",
        "viewpoints": "a hopeful maker, a sceptical accountant",
        "language": "Spanish",
        "collection_purpose": "our best pieces",
        "notes_entry_type": "newsletter-issue",
        "task_entry_type": "article",
        "image_role": "hero",
        "picture_entry_type": "project",
        "image_field": "cover",
        "drop_collection": "studio-photos",
        "picture_template": "from-photo",
        "quality": 82,
        "min_width": 1200,
        "min_sharpness": 60,
        "tag": "brand",
        "preset": "warm",
        "image_integration": "openai-images",
        "role": "hero",
        "style_prefix": "Documentary photograph, natural light, no text, no logos.",
        "style_note": "documentary workshop photo, warm light",
        "suggestion_key": "image_suggestion",
        "style": "a 1950s sci-fi pulp",
        "project_type": "project",
        "status_field": "stage",
        "done_value": "complete",
        "image_style": "A bright, hand-drawn poster",
        "attribution": "Grace Martin Franklin",
        "studio_name": "Mash & Burn Co.",
        "year_label": "MMXXVI",
        "card_series": "Workshop series",
        "newspaper_name": "The Raleigh Ledger",
        "footer": "A Mash & Burn tale",
        "compare_tag": "compare",
        "timezone": "America/New_York",
        "newsletter_body_field": "body",
        "agent": "writer",
        "message": "Draft a short post about it.",
        "playbooks": [],
        "since": "-14d",
        "title": "Brand board",
        "index_slug": "series-index",
        "log_entry_type": "article",
        "project_field": "project",
        "report_entry_type": "newsletter-issue",
        "report_body_field": "body",
        "draft_body_field": "body",
        "metric": "clicks",
        "resource_type": "supplier",
        "unavailable_text": "sold out",
        "notes_body_field": "body",
        "remixes": ["a haiku", "a limerick"],
        "document_role": "download",
        "preview_role": "preview",
        "cover_role": "cover",
        "find": ["face", "plate"],
        "kicker": "Workshop field guide",
        "scene": "a sunlit oak workbench",
        "season": "winter holidays",
        "season_tag": "winter",
        "watermark_text": "© Mash & Burn Co.",
        "position": "bottom-right",
        "event_entry_type": "event",
        "event_date": "data.date",
        "remind_at": "09:00",
        "mastodon_server": "mastodon.social",
        "card_title": "On this day, a year ago",
        "signup_type": "contact-request",
        "audience_name": "subscribers",
        "people_field": "collaborators",
        "person_type": "person",
        "consent_field": "ok_to_tag",
        "handle_field": "handle",
        "role_field": "role",
        "rsvp_type": "rsvp",
        "rsvp_event_field": "event",
        "send_at": "10:00",
        "start_here_collection": "featured",
        "badge_entry_type": "article",
        "badge_body_field": "body",
        "cabinet_collection": "featured",
        "network": "Bluesky",
        "post_type": "article",
        "max_length": 300,
        "orientation": "landscape",
        "post_length": 300,
        "launch_entry_type": "event",
        "workspace_name": "the Studio",
        "welcome_note": "Glad you're here. Start with **Start here**.",
        "launch_date": "data.date",
        "post_at": "09:00",
        "product_type": "article",
        "open_after": "26w",
        "queues": "commissions, orders, press, other",
        "categories": ["inquiry", "support", "feedback", "other"],
        "text_field": "body",
        "min_characters": 20,
        "document_url_field": "message",
        "capability_schema": {
            "type": "object",
            "required": ["name", "url", "capabilities"],
            "properties": {
                "name": {"type": "string", "minLength": 1},
                "url": {"type": "string", "pattern": "^https://"},
                "capabilities": {"type": "array", "minItems": 1, "items": {"type": "string"}},
            },
        },
    }
    people: list = []  # more users a test adds (tests/test_workflow_email.py `_person`) — removed with the workspace
    groups: list = []  # …and the other workspaces it makes for them
    yield SimpleNamespace(
        gid=gid,
        uid=uid,
        session=db_session,
        types=types,
        webhooks=webhooks,
        values=values,
        providers=providers,
        ai=transport,
        people=people,
        groups=groups,
    )

    from marvin.db.models.groups.agents import WorkspaceAgentModel
    from marvin.db.models.groups.automation_executions import AutomationActionExecutionModel, AutomationExecutionModel
    from marvin.db.models.groups.automations import WorkspaceAutomationModel
    from marvin.services.group.group_purge import purge_group_dependents

    db_session.rollback()
    db_session.query(AutomationActionExecutionModel).filter(AutomationActionExecutionModel.group_id == gid).delete()
    db_session.query(AutomationExecutionModel).filter(AutomationExecutionModel.group_id == gid).delete()
    db_session.query(WorkspaceAutomationModel).filter(WorkspaceAutomationModel.group_id == gid).delete()
    db_session.query(IntegrationModel).filter(IntegrationModel.group_id == gid).delete()
    db_session.query(WorkspaceAgentModel).filter(WorkspaceAgentModel.group_id.in_([gid, *groups])).delete()  # agent steps (no cascade)
    db_session.query(WorkspaceAISettingsModel).filter(WorkspaceAISettingsModel.group_id == gid).delete()
    purge_group_dependents(db_session, gid)
    from marvin.db.models.groups.workflow_email_sends import WorkflowEmailSendModel
    from marvin.db.models.users.workspace_members import WorkspaceMembers

    db_session.query(WorkflowEmailSendModel).filter(WorkflowEmailSendModel.group_id == gid).delete()
    db_session.query(WorkspaceMembers).filter(WorkspaceMembers.user_id.in_([uid, *people])).delete()
    db_session.query(Users).filter(Users.id.in_([uid, *people])).delete()
    db_session.query(Groups).filter(Groups.id.in_([gid, *groups])).delete()
    db_session.commit()


def _person(ws, username: str, *, email: str | None = None, group_id=None, member: bool = True, role=WorkspaceRole.EDITOR) -> Users:
    gid = group_id or ws.gid
    uid = uuid.uuid4()
    ws.session.execute(
        Users.__table__.insert().values(
            id=uid, group_id=gid, username=f"{username}-{uid.hex[:6]}", email=email or f"{username}-{uid.hex[:6]}@t.test", full_name=username.title(),
            password="x", is_superuser=False, platform_role="NONE", auth_method="MARVIN",
        )
    )  # fmt: skip
    ws.people.append(uid)
    if member:
        ws.session.add(WorkspaceMembers(session=ws.session, user_id=uid, group_id=gid, workspace_role=role))
    ws.session.commit()
    return ws.session.get(Users, uid)


@pytest.fixture
def outbox(monkeypatch):
    """Mail goes nowhere: what the workspace's sender was asked to send, as [(to, subject, html)]."""
    sent: list[tuple[str, str, str]] = []
    monkeypatch.setattr(email_senders, "email_ready", lambda *a, **k: True)
    monkeypatch.setattr(email_senders.WorkspaceEmailSender, "send", lambda self, to, subject, html: sent.append((to, subject, html)) or True)
    return sent


def _install_workflow(ws, slug: str, trigger: str, actions: list[dict], when: list[dict] | None = None):
    """A hand-written workflow in the fixture workspace (a sender for a recipe's event)."""
    from marvin.db.models.groups.automations import WorkspaceAutomationModel

    row = WorkspaceAutomationModel(
        session=ws.session,
        group_id=ws.gid,
        name=slug,
        slug=slug,
        enabled=True,
        definition={"trigger": {"type": "event", "event": trigger}, "conditions": when or [], "actions": actions},
    )
    ws.session.add(row)
    ws.session.commit()
    return row


def _entry(ws, type_slug: str, title: str, *, status: str = "draft", data: dict | None = None, summary: str | None = None, metadata=None):
    from marvin.db.models.platform import Entries

    entry = Entries(
        session=ws.session,
        group_id=ws.gid,
        entry_type_id=ws.types[type_slug],
        title=title,
        slug=f"{title.lower().replace(' ', '-')}-{ws.gid.hex[:6]}",
        status=status,
        data_json=data or {},
        metadata_json=metadata or {},
        summary=summary,
    )
    ws.session.add(entry)
    ws.session.commit()
    return entry


def _reload(ws, entry):
    from marvin.db.models.platform import Entries

    ws.session.expire_all()
    return ws.session.get(Entries, entry.id)


def _fire(ws, event_type: str, document: dict, *, entity=None, entity_type: str | None = None, user_id=None, correlation_id: str = "corr-1"):
    """Dispatch one event to the engine exactly as the reaction listener would build it."""
    ctx = event_context(event_type, document, entity_id=entity, entity_type=entity_type, user_id=user_id, correlation_id=correlation_id)
    ran = run_automations_for_event(ws.session, ws.gid, ctx, recorder=ExecutionRecorder(ws.session, ws.gid))
    ws.session.expire_all()
    return ran


def _entry_doc(entry, **extra) -> dict:
    return {"entry_id": str(entry.id), "entry_title": entry.title, "entry_type": None, "workspace_id": None, **extra}


def _runs(ws, slug: str):
    from marvin.db.models.groups.automation_executions import AutomationExecutionModel

    rows = ws.session.query(AutomationExecutionModel).filter_by(group_id=ws.gid, automation_slug=slug).all()
    # Two runs can start in the same tick: one resumed from another (retry_of) comes after it, whatever the clock says.
    return sorted(rows, key=lambda r: (r.started_at, r.retry_of_id is not None))


def _http(monkeypatch, *, status: int = 200, body: dict | None = None):
    """Mock the webhook step's single httpx call; returns the list of (method, url, json) it saw."""
    calls: list[tuple[str, str, dict]] = []
    payload = body or {"ok": True}

    def request(method, url, **kw):
        calls.append((method, url, kw.get("json")))
        return SimpleNamespace(status_code=status, is_success=200 <= status < 300, text=json.dumps(payload), json=lambda: payload)

    monkeypatch.setattr(httpx, "request", request)
    return calls
