"""Fixtures and helpers that several test modules share, first written for ``test_audience_submissions``."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import BackgroundTasks

from marvin.db.models.groups.groups import Groups
from marvin.db.models.platform.entries import Entries
from marvin.db.models.platform.entry_types import EntryTypes
from marvin.db.models.users.roles import WorkspaceRole
from marvin.routes.publish import forms_controller
from marvin.schemas.platform.entry_type_rendering import CapabilitiesDefinition, SubmissionConfig
from marvin.services.entries.entry_service import EntryService
from marvin.services.security.submission_protection import Verdict
from tests._content_role_gates import _sign_in, workspace  # noqa: F401

P = "/api/groups/audience"
API = "/api/platform"
FIELDS = {
    "fields": [
        {"key": "name", "label": "Your name", "type": "text"},
        {"key": "email", "label": "Email", "type": "text"},
        {"key": "message", "label": "Message", "type": "textarea"},
    ]
}


def _caps(listed=None, **submission):
    caps = {"publishable": False, "submittable": True, "submission": submission}
    return caps if listed is None else {**caps, "listed": listed}


def _type(session, gid, slug, name=None, caps=None, icon=None, order=0):
    t = EntryTypes(session=session, group_id=gid, slug=slug, name=name or slug.title(), icon=icon, sort_order=order,
                   schema_json=FIELDS, capabilities_json=caps)  # fmt: skip
    session.add(t)
    session.commit()
    return t


@pytest.fixture
def verdict(monkeypatch):
    """Pin submission protection's verdict: `verdict.flag = True` makes the next submissions suspicious."""
    state = SimpleNamespace(flag=False)
    monkeypatch.setattr(
        forms_controller, "evaluate", lambda policy, data, ip: Verdict(reasons=["blocked_domain:example.com"]) if state.flag else Verdict()
    )
    return state


@pytest.fixture
def site(workspace, db_session, verdict):  # noqa: F811
    """A workspace with: a message form by default (contact), one set explicitly (workshop), a content form (testimonial, destination
    entries, listed), a signup form (newsletter), and an ordinary type (note). The Audience forms are unlisted, as the migration and
    the destination default make them."""
    gid = workspace.gid
    group = db_session.get(Groups, gid)
    types = SimpleNamespace(
        contact=_type(db_session, gid, "contact", "Contact", {"publishable": False, "submittable": True, "listed": False}, icon="✉️", order=1),
        workshop=_type(
            db_session, gid, "workshop", "Workshop enquiry", _caps(listed=False, destination="audience", kind="message"), icon="🛠", order=2
        ),
        testimonial=_type(db_session, gid, "testimonial", "Testimonial", _caps(destination="entries"), order=3),
        newsletter=_type(db_session, gid, "newsletter", "Newsletter", _caps(listed=False, kind="signup", matchField="email"), order=4),
        note=_type(db_session, gid, "note", "Note", None, order=5),
    )
    made = SimpleNamespace(ws=workspace, session=db_session, gid=gid, group=group, types=types)

    def submit(entry_type, data, ip="203.0.113.77", flag=False):
        verdict.flag = flag
        request = SimpleNamespace(headers={"user-agent": "pytest-agent", "referer": "https://site.test/contact"}, client=SimpleNamespace(host=ip))
        caps = CapabilitiesDefinition(**(entry_type.capabilities_json or {}))
        cfg = caps.submission or SubmissionConfig()
        bg = BackgroundTasks()
        response = forms_controller._submit_to_entry_type(entry_type, cfg, dict(data), request, group, bg, db_session)
        events = [(t.kwargs["event"].event_type.name, t.kwargs["event"].document_data) for t in bg.tasks]
        db_session.expire_all()
        return db_session.get(Entries, response.submission_id), events

    made.submit = submit
    return made


def _client(site, role=WorkspaceRole.EDITOR):
    return _sign_in(site.ws, role)


def _back_date(site, entry, **delta):
    entry.created_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(**delta)
    site.session.commit()


@pytest.fixture
def filled(site):
    """One entry of each type, the forms' ones made by real submissions."""
    t = site.types
    entries = SimpleNamespace(
        contact=site.submit(t.contact, {"name": "Ann", "email": "ann@x.test", "message": "Hello there"})[0],
        workshop=site.submit(t.workshop, {"name": "Bo", "email": "bo@x.test", "message": "A workshop?"})[0],
        testimonial=site.submit(t.testimonial, {"name": "Cy", "email": "cy@x.test", "message": "Great"})[0],
        newsletter=site.submit(t.newsletter, {"email": "dee@x.test"})[0],
    )
    svc = EntryService(site.session, site.gid, integration_id="test")
    entries.note = svc.create({"entry_type_id": t.note.id, "title": "A note", "slug": "a-note", "status": "inbox", "data_json": {}})
    site.session.commit()
    return SimpleNamespace(site=site, **vars(entries))
