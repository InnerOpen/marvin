"""The public form URL, driven over HTTP with a real API client token, as a site calls it:
``GET /api/publish/{workspace}/forms/{slug}`` and ``POST .../submit``. The slug is a submittable entry type's.

Sites hard-code these URLs, so the definition, the response bodies, the CAPTCHA, the rate limit, the accepted
permissions and the events are pinned here. The old Forms tables still hold rows, which none of these URLs reach.
"""

import subprocess
import sys
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pytest import fixture

from marvin.app import app
from marvin.core.permissions import Permissions
from marvin.db.models.groups import Groups
from marvin.db.models.groups.preferences import GroupPreferencesModel
from marvin.db.models.platform import APIClients, Entries, EntryTypes, Forms, FormSubmissions
from marvin.db.models.users.users import Users
from marvin.repos.all_repositories import get_repositories
from marvin.services import form_submissions
from marvin.services.event_bus_service.event_bus_service import EventBusService
from marvin.services.group.group_purge import purge_group_dependents
from marvin.services.security.captcha_service import CaptchaService

SCHEMA = {
    "fields": [
        {"key": "email", "label": "Email", "type": "text", "required": True},
        {"key": "message", "label": "Message", "type": "textarea"},
    ]
}
NEWSLETTER = {
    "successMessage": "You're on the list",
    "enableHoneypot": True,
    "honeypotField": "_website",
    "rateLimitMax": 2,
    "rateLimitWindowSeconds": 3600,
}
INQUIRY = {
    "successMessage": "Thanks, we'll be in touch",
    "redirectUrl": "https://example.com/thanks",
    "enableHoneypot": False,
    "enableCaptcha": True,
    "captchaProvider": "turnstile",
    "captchaSiteKey": "site-key",
    "captchaSecretRef": "{{CAPTCHA_SECRET}}",
}


@fixture
def site(db_session):
    """A workspace with the two forms a site posts to, submission checks off and a surge threshold of two."""
    gid = uuid.uuid4()
    marker = gid.hex[:8]
    group = Groups(session=db_session, name=f"url-{marker}", slug=f"url-{marker}")
    group.id = gid
    db_session.add(group)
    db_session.flush()
    uid = uuid.uuid4()  # an API client records who made it
    db_session.execute(
        Users.__table__.insert().values(
            id=uid,
            group_id=gid,
            username=f"url-{marker}",
            email=f"url-{marker}@t.test",
            full_name="URL",
            password="x",
            is_superuser=False,
            platform_role="NONE",
            auth_method="MARVIN",
        )
    )
    types = {}
    for slug, name, submission in (("newsletter", "Newsletter", NEWSLETTER), ("inquiry", "Inquiry", INQUIRY)):
        entry_type = EntryTypes(
            session=db_session,
            group_id=gid,
            name=name,
            slug=slug,
            description=f"The {slug} form",
            schema_json=SCHEMA,
            capabilities_json={"submittable": True, "publishable": False, "submission": submission},
        )
        db_session.add(entry_type)
        types[slug] = entry_type
    prefs = GroupPreferencesModel(session=db_session, group_id=gid)
    prefs.group_id = gid
    prefs.submission_protection_json = {"mode": "off", "surge_threshold": 2}
    db_session.add(prefs)
    db_session.commit()
    type_ids = {slug: entry_type.id for slug, entry_type in types.items()}

    yield SimpleNamespace(id=gid, user_id=uid, slug=group.slug, name=group.name, types=type_ids, session=db_session)

    db_session.rollback()
    for model in (Entries, EntryTypes, APIClients, GroupPreferencesModel):
        db_session.query(model).filter(model.group_id == gid).delete()
    purge_group_dependents(db_session, gid)
    db_session.query(Users).filter(Users.id == uid).delete()
    db_session.query(Groups).filter(Groups.id == gid).delete()
    db_session.commit()


@fixture
def events(monkeypatch):
    sent = []

    def record(self, **kwargs):
        sent.append((kwargs["event_type"].name, kwargs))

    monkeypatch.setattr(EventBusService, "dispatch", record)
    return sent


def _caller(site, *permissions, ip="203.0.113.7") -> TestClient:
    repos = get_repositories(site.session, group_id=site.id)
    created = repos.api_clients.create(
        {"name": f"site-{uuid.uuid4().hex[:8]}", "permissions": dict.fromkeys(permissions, True), "created_by": site.user_id}
    )
    headers = {"Authorization": f"Bearer {created.token}", "User-Agent": "site/1.0"}
    return TestClient(app, headers=headers, client=(ip, 50000))  # the socket peer: the API no longer believes a header from just anyone


def _url(site, slug, suffix="") -> str:
    return f"/api/publish/{site.slug}/forms/{slug}{suffix}"


def _entries(site, slug):
    site.session.expire_all()
    return site.session.query(Entries).filter(Entries.entry_type_id == site.types[slug]).all()


def test_the_form_definition(site):
    caller = _caller(site, Permissions.READ_PUBLISHED_ENTRIES)

    assert caller.get(_url(site, "newsletter")).json() == {
        "slug": "newsletter",
        "name": "Newsletter",
        "description": "The newsletter form",
        "formSchema": SCHEMA,
        "metadata": {"successMessage": "You're on the list", "honeypotField": "_website", "captcha": None},
    }
    assert caller.get(_url(site, "inquiry")).json()["metadata"] == {
        "successMessage": "Thanks, we'll be in touch",
        "honeypotField": None,
        "captcha": {"provider": "turnstile", "siteKey": "site-key"},
    }


@pytest.mark.parametrize("permission", [Permissions.WRITE_FORM_SUBMISSIONS, Permissions.WRITE_PUBLIC_ENTRIES])
def test_either_submit_permission_makes_an_inbox_entry_and_sends_the_event(site, events, permission):
    caller = _caller(site, permission)

    response = caller.post(_url(site, "newsletter", "/submit"), json={"email": "ada@example.com", "message": "hi", "_website": ""})

    assert response.status_code == 200, response.text
    (entry,) = _entries(site, "newsletter")
    assert response.json() == {"success": True, "message": "You're on the list", "submissionId": str(entry.id), "redirectUrl": None}
    assert entry.status == "inbox" and entry.data_json == {"email": "ada@example.com", "message": "hi"}
    assert entry.metadata_json["submission"]["ip_address"] == "203.0.113.7"

    assert [name for name, _ in events] == ["entry_created", "form_submission_received"]
    sent = events[-1][1]
    assert (sent["integration_id"], sent["entity_type"], sent["entity_id"]) == ("form_management", "entry", entry.id)
    data = sent["document_data"]
    assert (data.form_id, data.form_name, data.submission_id) == (site.types["newsletter"], "Newsletter", entry.id)
    assert (data.workspace_id, data.workspace_name, data.status, data.flagged) == (site.id, site.name, "inbox", False)
    assert (data.ip_address, data.user_agent, data.duplicate) == ("203.0.113.7", "site/1.0", False)
    assert data.submission_data == {"email": "ada@example.com", "message": "hi"}


def test_a_token_without_a_submit_permission_is_refused(site, events):
    response = _caller(site, Permissions.READ_PUBLISHED_ENTRIES).post(_url(site, "newsletter", "/submit"), json={"email": "a@example.com"})

    assert response.status_code == 403
    assert not _entries(site, "newsletter") and not events


def test_a_filled_honeypot_is_accepted_and_dropped(site, events):
    response = _caller(site, Permissions.WRITE_FORM_SUBMISSIONS).post(
        _url(site, "newsletter", "/submit"), json={"email": "a@example.com", "_website": "spam.example"}
    )

    assert response.status_code == 200
    assert response.json() == {"success": True, "message": "You're on the list", "submissionId": None, "redirectUrl": None}
    assert not _entries(site, "newsletter") and not events


def test_values_are_checked_against_the_entry_types_schema(site, events):
    response = _caller(site, Permissions.WRITE_FORM_SUBMISSIONS).post(_url(site, "newsletter", "/submit"), json={"message": "no email"})

    assert response.status_code == 400 and response.json()["detail"].startswith("Validation failed")
    assert not _entries(site, "newsletter") and not events


def test_the_rate_limit_is_per_ip(site, events):
    submit = _url(site, "newsletter", "/submit")
    caller = _caller(site, Permissions.WRITE_FORM_SUBMISSIONS)

    statuses = [caller.post(submit, json={"email": f"p{n}@example.com"}).status_code for n in range(3)]

    assert statuses == [200, 200, 429]
    assert len(_entries(site, "newsletter")) == 2
    other = _caller(site, Permissions.WRITE_FORM_SUBMISSIONS, ip="203.0.113.8")
    assert other.post(submit, json={"email": "q@example.com"}).status_code == 200


def test_a_surge_is_announced_once(site, events):
    caller = _caller(site, Permissions.WRITE_FORM_SUBMISSIONS)
    for n in range(2):
        caller.post(_url(site, "newsletter", "/submit"), json={"email": f"s{n}@example.com"})
    other = _caller(site, Permissions.WRITE_FORM_SUBMISSIONS, ip="203.0.113.9")
    other.post(_url(site, "newsletter", "/submit"), json={"email": "s2@example.com"})

    (surge,) = [kwargs for name, kwargs in events if name == "submission_surge_detected"]
    assert surge["document_data"].form_id == site.types["newsletter"]
    assert surge["document_data"].submission_count == 2


def test_the_captcha(site, events, monkeypatch):
    seen = []

    async def verify(self, token, provider="hcaptcha", secret_key=None):
        seen.append((token, provider))
        return token == "good"

    monkeypatch.setattr(CaptchaService, "verify", verify)
    caller = _caller(site, Permissions.WRITE_FORM_SUBMISSIONS)
    submit = _url(site, "inquiry", "/submit")

    refused = caller.post(submit, json={"email": "a@example.com", "captchaToken": "bad"})

    assert refused.status_code == 400 and refused.json() == {"detail": "CAPTCHA verification failed"}
    assert not _entries(site, "inquiry") and not events

    accepted = caller.post(submit, json={"email": "a@example.com", "captchaToken": "good"})

    (entry,) = _entries(site, "inquiry")
    assert accepted.json() == {
        "success": True,
        "message": "Thanks, we'll be in touch",
        "submissionId": str(entry.id),
        "redirectUrl": "https://example.com/thanks",
    }
    assert entry.data_json == {"email": "a@example.com"}  # the token is not stored
    assert seen == [("bad", "turnstile"), ("good", "turnstile")]


def test_an_unknown_slug_is_not_found(site, events):
    caller = _caller(site, Permissions.READ_PUBLISHED_ENTRIES, Permissions.WRITE_FORM_SUBMISSIONS)

    assert caller.get(_url(site, "nope")).status_code == 404
    response = caller.post(_url(site, "nope", "/submit"), json={"email": "a@example.com"})
    assert response.status_code == 404 and response.json() == {"detail": "Form not found"}


# ── The retired Forms system: its rows are kept, and no URL reaches them ──


@fixture
def old_form(site):
    """A published row of the old Forms table with one stored submission, as an upgraded install still has."""
    form = Forms(session=site.session, group_id=site.id, name="Old contact", slug="contact", status="published")
    form.id = uuid.uuid4()
    site.session.add(form)
    site.session.flush()
    submission = FormSubmissions(session=site.session, form_id=form.id, group_id=site.id, data_json={"message": "from then"})
    site.session.add(submission)
    site.session.commit()
    return SimpleNamespace(id=form.id, submission_id=submission.id)


def _kept(site, old_form) -> list[dict]:
    site.session.expire_all()
    return [row.data_json for row in site.session.query(FormSubmissions).filter(FormSubmissions.form_id == old_form.id)]


@pytest.mark.parametrize("entry_type_takes_the_slug", [False, True])
def test_a_slug_only_an_old_form_has_is_not_found(site, events, old_form, entry_type_takes_the_slug):
    if entry_type_takes_the_slug:  # an entry type that takes no submissions is not a form either
        site.session.add(EntryTypes(session=site.session, group_id=site.id, name="Contact page", slug="contact", schema_json=SCHEMA))
        site.session.commit()
    caller = _caller(site, Permissions.READ_PUBLISHED_ENTRIES, Permissions.WRITE_FORM_SUBMISSIONS)

    definition = caller.get(_url(site, "contact"))
    submitted = caller.post(_url(site, "contact", "/submit"), json={"message": "now"})

    assert (definition.status_code, submitted.status_code) == (404, 404)
    assert definition.json() == submitted.json() == {"detail": "Form not found"}
    assert _kept(site, old_form) == [{"message": "from then"}] and not events


def test_an_old_submission_is_no_longer_read_by_workflows(site, old_form):
    assert form_submissions.load(site.session, site.id, old_form.submission_id) is None


def test_the_management_routes_are_gone(client):
    assert not [path for path in app.openapi()["paths"] if path.startswith("/api/platform/forms")]
    assert client.get("/api/platform/forms").status_code == 404
    assert client.get(f"/api/platform/forms/{uuid.uuid4()}/submissions").status_code == 404


def test_the_old_tables_stay_in_the_models_metadata():
    """Backup, engine copy and schema comparison read the metadata. No route imports these models now, so the models
    package has to: checked in a fresh interpreter, where nothing else has imported them."""
    code = "from marvin.db.models import SqlAlchemyBase as B; print(sorted(t for t in B.metadata.tables if t.startswith('form')))"

    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)

    assert result.stdout.strip().splitlines()[-1] == "['form_rate_limits', 'form_submissions', 'forms']"
