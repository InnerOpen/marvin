"""Text a workspace wrote is rendered by a sandboxed Jinja, and the values sent with it are data, never template code."""

import os
from types import SimpleNamespace

import pytest

from marvin.routes.publish.forms_controller import _derive_submission_title
from marvin.services.email.email_service import EmailService

ESCAPE = "{{ cycler.__init__.__globals__.os.getcwd() }}"


@pytest.fixture
def workspace_variables(monkeypatch):
    values = {"SHOP_NAME": "Leather & Co", "NAME": "from the workspace"}
    monkeypatch.setattr("marvin.services.secrets.resolver._get_variable", lambda slug, gid: values.get(slug))
    return values


def _render(custom_html: str, variables: dict, subject: str = "Hello") -> tuple[str, str]:
    template = SimpleNamespace(custom_html=custom_html, subject=subject, body_markdown="", template_type="", group_id="G")
    return EmailService(group_id="G").render_db_template(template, variables)


def test_email_render_with_template_code_in_a_value_sends_it_as_text(workspace_variables):
    subject, html = _render("<p>Invited by {{inviter_name}}</p>", {"inviter_name": "{{ 7*7 }}"}, subject="From {{ inviter_name }}")

    assert subject == "From {{ 7*7 }}"
    assert html == "<p>Invited by {{ 7*7 }}</p>"


def test_email_render_with_a_template_reaching_for_python_runs_nothing(workspace_variables):
    subject, html = _render(ESCAPE, {}, subject=ESCAPE)

    assert os.getcwd() not in html
    assert os.getcwd() not in subject


def test_email_render_fills_per_send_values_and_workspace_variables(workspace_variables):
    _, html = _render("{{ SHOP_NAME }}: {{ name }} {{NAME}} {{ missing }}.", {"name": "Grace", "NAME": "from the send"})

    assert html == "Leather & Co: Grace from the send ."


def test_submission_title_with_a_template_reaching_for_python_runs_nothing():
    title = _derive_submission_title(SimpleNamespace(title_template=ESCAPE), SimpleNamespace(name="Contact"), {"message": "Hi there"})

    assert title == "Hi there"
