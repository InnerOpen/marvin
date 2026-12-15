"""PATCH and test-send on /api/platform/email/templates behave as the workspace email-template routes do."""

import pytest

from marvin.db.models.groups.email_templates import EmailTemplateModel
from marvin.db.models.users.roles import WorkspaceRole
from marvin.services.email.email_service import EmailService
from marvin.services.event_bus_service.event_bus_service import EventBusService
from tests.signed_in import team  # noqa: F401 — fixture


@pytest.fixture
def template(db_session, team):  # noqa: F811
    row = EmailTemplateModel(session=db_session)
    row.group_id, row.template_type, row.name = team.gid, "invitation", "Invite"
    row.subject, row.body_markdown, row.enabled = "Join us", "No link here.", True
    db_session.add(row)
    db_session.commit()
    yield f"/api/platform/email/templates/{row.id}"
    db_session.rollback()
    db_session.query(EmailTemplateModel).filter(EmailTemplateModel.group_id == team.gid).delete()
    db_session.commit()


def test_an_update_is_announced_and_cannot_become_a_password_reset(team, template, monkeypatch):  # noqa: F811
    sent = []
    monkeypatch.setattr(EventBusService, "dispatch", lambda self, **kwargs: sent.append(kwargs["event_type"].name))
    client = team.client(WorkspaceRole.ADMIN)

    assert client.patch(template, json={"template_type": "password_reset"}).status_code == 422
    assert client.patch(template, json={"name": "Invite 2"}).status_code == 200
    assert sent == ["email_template_updated"]


def test_a_test_send_warns_about_missing_variables_and_still_sends(team, template, monkeypatch):  # noqa: F811
    delivered = []
    monkeypatch.setattr(EmailService, "_can_send", lambda self: True)
    monkeypatch.setattr(EmailService, "__init__", _init_with(delivered))

    res = team.client(WorkspaceRole.ADMIN).post(f"{template}/test", json={"recipient_email": "a@example.com"})

    assert res.status_code == 200, res.text
    assert "required variables were missing" in res.json()["warning"]
    assert delivered == ["a@example.com"]


def _init_with(delivered: list):
    from types import SimpleNamespace

    real = EmailService.__init__

    def init(self, *args, **kwargs):
        real(self, *args, **kwargs)
        self.sender = SimpleNamespace(send=lambda to, subject, html: delivered.append(to) or True)

    return init


def _workspace_route(team, template: str) -> str:  # noqa: F811
    return f"/api/platform/workspaces/{team.gid}/email-templates/{template.rsplit('/', 1)[1]}"


@pytest.mark.parametrize("url_of", [lambda team, template: template, _workspace_route], ids=["platform", "workspace"])  # noqa: F811
def test_both_update_routes_apply_the_same_rules(team, template, url_of):  # noqa: F811
    client = team.client(WorkspaceRole.ADMIN)
    url = url_of(team, template)

    changed = client.patch(url, json={"name": "Renamed", "subject": "Hello", "description": "About"})
    assert changed.status_code == 200, changed.text
    assert (client.get(url).json()["name"], client.get(url).json()["subject"]) == ("Renamed", "Hello")

    cleared = client.patch(url, json={"description": ""})
    assert cleared.status_code == 200 and cleared.json()["description"] is None
    assert client.patch(url, json={"name": None}).status_code == 422  # was a 500 from the database
    assert client.get(url).json()["name"] == "Renamed"


def test_the_platform_update_checks_its_values(team, template):  # noqa: F811
    client = team.client(WorkspaceRole.ADMIN)

    res = client.patch(template, json={"enabled": "not a flag"})

    assert res.status_code == 422 and res.json()["detail"].startswith("enabled:")


@pytest.mark.parametrize("url_of", [lambda team, template: template, _workspace_route], ids=["platform", "workspace"])  # noqa: F811
def test_a_test_send_that_fails_says_why_once(team, template, url_of, monkeypatch):  # noqa: F811
    monkeypatch.setattr(EmailService, "_can_send", lambda self: False)

    res = team.client(WorkspaceRole.ADMIN).post(f"{url_of(team, template)}/test", json={"recipient_email": "a@example.com"})

    assert res.status_code == 500
    assert res.json()["detail"] == "Failed to send test email. Check SMTP configuration."


def test_the_workspace_test_send_also_sends_a_template_with_missing_variables(team, template, monkeypatch):  # noqa: F811
    delivered = []
    monkeypatch.setattr(EmailService, "_can_send", lambda self: True)
    monkeypatch.setattr(EmailService, "__init__", _init_with(delivered))

    res = team.client(WorkspaceRole.ADMIN).post(f"{_workspace_route(team, template)}/test", json={"recipient_email": "a@example.com"})

    assert res.status_code == 200, res.text  # it used to refuse with a 500
    assert "required variables were missing" in res.json()["warning"] and delivered == ["a@example.com"]
