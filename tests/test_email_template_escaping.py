"""Values put into an email's HTML are text. The HTML that Marvin and a template's author write stays HTML."""

import uuid
from types import SimpleNamespace

import pytest
from html2text import html2text

from marvin.db.models.users.roles import WorkspaceRole
from marvin.routes.groups.smtp_controller import SMTPProfilesController
from marvin.services import alerting
from marvin.services.automation.actions import email as email_step
from marvin.services.email.email_service import EmailService, EmailTemplate
from marvin.services.email.system_templates import SYSTEM_TEMPLATES, TEMPLATE_BY_TYPE
from tests.signed_in import team  # noqa: F401 — fixture

VALUE = '<img src="x">'
AS_TEXT = "&lt;img src=&#34;x&#34;&gt;"


class Outbox:
    def __init__(self):
        self.sent: list[tuple[str, str]] = []

    def send(self, to: str, subject: str, html: str) -> bool:
        self.sent.append((subject, html))
        return True


@pytest.fixture
def service(monkeypatch):
    monkeypatch.setattr(EmailService, "_can_send", lambda self: True)
    return EmailService(sender=Outbox())


def _render(variables: dict, custom_html: str = "", body_markdown: str = "", subject: str = "Hello") -> tuple[str, str]:
    template = SimpleNamespace(custom_html=custom_html, subject=subject, body_markdown=body_markdown, template_type="", group_id=None)
    return EmailService().render_db_template(template, variables)


def _custom(source: str, **variables) -> str:
    return _render(variables, custom_html=source)[1]


# --- Built-in emails with ordinary values read as they did -----------------------------------------

ORDINARY = {
    "workspace_name": "Leather & Co",
    "inviter_name": "Grace O'Brien",
    "invitation_url": "https://example.com/register?token=abc&next=1",
    "reset_url": "https://example.com/reset?token=abc",
    "login_url": "https://example.com/login",
    "settings_url": "https://example.com/settings",
    "username": "grace",
    "first_name": "Grace",
    "expiry_hours": "24",
    "title": "Sync failed",
    "summary": 'The "Shop" connection stopped.',
    "integration_name": "Shop",
    "provider_name": "Acme",
    "code": "auth",
    "variable": "this",
}


def _link(url: str) -> str:
    return f'<a href="{url}">{url}</a>'


BUILT_IN = {
    "invitation": (
        "You've been invited to join Leather & Co",
        "<p>Grace O'Brien has invited you to join <strong>Leather &amp; Co</strong>.</p>\n"
        "<p>Click the link below to accept the invitation and get started:</p>\n"
        f"<p>{_link('https://example.com/register?token=abc&amp;next=1')}</p>\n"
        "<p>If you weren't expecting this invitation, you can safely ignore this email. The link will expire in 7 days.</p>",
    ),
    "password_reset": (
        "Reset your Marvin password",
        "<p>We received a request to reset the password for your account (grace).</p>\n"
        "<p>Click the link below to choose a new password. This link expires in 24 hours:</p>\n"
        f"<p>{_link('https://example.com/reset?token=abc')}</p>\n"
        "<p>If you didn't request a password reset, you can safely ignore this email. Your password will not be changed.</p>",
    ),
    "welcome": (
        "Welcome to Leather & Co!",
        "<p>Welcome, <strong>Grace</strong>!</p>\n"
        "<p>Your account has been created and you're now a member of <strong>Leather &amp; Co</strong>.</p>\n"
        "<p>Click the link below to log in:</p>\n"
        f"<p>{_link('https://example.com/login')}</p>\n"
        "<p>Need help? Reach out to your workspace administrator.</p>",
    ),
    "integration_alert": (
        "Sync failed",
        "<p>The &quot;Shop&quot; connection stopped.</p>\n"
        "<p>Connection: <strong>Shop</strong> (Acme) · error code `auth`</p>\n"
        f"<p>{_link('https://example.com/settings')}</p>\n"
        "<p>You get one email when the alert opens, a reminder while it stays open, and one when it is resolved — "
        "never one per affected item.</p>",
    ),
    "custom": ("Notification from Leather & Co", "<p>Write your message here. Use <strong>this</strong> for dynamic values.</p>"),
}


@pytest.mark.parametrize("template_type", [t.template_type for t in SYSTEM_TEMPLATES])
def test_built_in_template_with_ordinary_values_is_unchanged(template_type):
    definition = TEMPLATE_BY_TYPE[template_type]

    subject, html = _render(ORDINARY, body_markdown=definition.body_markdown, subject=definition.subject)

    expected_subject, expected_body = BUILT_IN[template_type]
    assert subject == expected_subject
    assert expected_body in html


def test_built_in_fallback_emails_are_unchanged(service, monkeypatch):
    monkeypatch.setattr(EmailService, "_get_db_template", lambda *args: None)
    monkeypatch.setattr("marvin.services.email.system_email_events.system_email_route", lambda *args: None)

    service.send_forgot_password("a@example.com", "https://example.com/reset?token=abc", username="Grace O'Brien")
    service.send_invitation("a@example.com", "https://example.com/register?token=abc")
    service.send_test_email("a@example.com")

    (_, reset), (_, invite), (_, test) = service.sender.sent
    assert "We received a request to reset the password for Grace O&#x27;Brien." in reset
    assert "If you didn't request this, you can safely ignore this email." in reset
    assert "You have been invited to join" in invite
    assert "Please click the button above to accept the invitation." in invite
    assert "This is a test email" in test
    assert "Please click the button above to test the email." in test


def test_alert_email_keeps_its_line_breaks_and_escapes_its_values():
    message = alerting.AlertMessage(title="Down", summary=VALUE, detail="it's broken", reason="On.", link="/x", scope="A & B", path="/x")

    html = EmailService().render(alerting._email_template(message))

    assert "&lt;img src=&quot;x&quot;&gt;<br><br>it&#x27;s broken" in html
    assert "Scope: A &amp; B<br>On.<br>/x" in html


def test_workflow_email_body_is_still_markdown_in_the_layout():
    session = SimpleNamespace(get=lambda model, key: SimpleNamespace(name="Shop"))
    action = {"subject": "Hi", "body": "**Bold** and ${event.text}"}

    _, _, html = email_step.render_email(session, uuid.uuid4(), action, {"event": {"text": VALUE}}, False)

    assert "<p><strong>Bold</strong> and &lt;img src=&quot;x&quot;&gt;</p>" in html


# --- Custom HTML -----------------------------------------------------------------------------------


def test_custom_html_shows_a_value_as_text_and_leaves_the_subject_plain():
    subject, html = _render(
        {"submission_data": {"name": VALUE}},
        custom_html="<p>From {{ submission_data.name }}</p>",
        subject="From {{ submission_data.name }} & co",
    )

    assert html == f"<p>From {AS_TEXT}</p>"
    assert subject == f"From {VALUE} & co"


def test_custom_html_that_loops_over_submitted_values_shows_each_as_text():
    html = _custom("{% for key, value in data.items() %}{{ key }}={{ value }};{% endfor %}", data={VALUE: VALUE})

    assert html == f"{AS_TEXT}={AS_TEXT};"


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("{{ lines|join('<br>') }}", "A&amp;B<br>&lt;i&gt;"),
        ("{{ '<br>'.join(lines) }}", "A&amp;B<br>&lt;i&gt;"),
        ("{{ text|replace('\\n', '<br>') }}", "A&amp;B<br>&lt;i&gt;"),
        ("{{ text.replace('\\n', '<br>') }}", "A&amp;B<br>&lt;i&gt;"),
        ("{{ '<b>' ~ lines[1] ~ '</b>' }}", "<b>&lt;i&gt;</b>"),
        ("{{ '<b>' + lines[1] + '</b>' }}", "<b>&lt;i&gt;</b>"),
        ("{{ '<b>%s</b>' % lines[1] }}", "<b>&lt;i&gt;</b>"),
        ("{{ '<b>%s</b>'|format(lines[1]) }}", "<b>&lt;i&gt;</b>"),
        ("{{ '<b>{}</b>'.format(lines[1]) }}", "<b>&lt;i&gt;</b>"),
        ("{{ missing|default('&mdash;') }}", "&mdash;"),
        ("{{ missing or '<em>there</em>' }}", "<em>there</em>"),
        ("{% set rule = '<hr>' %}{{ rule }}", "<hr>"),
        ("{{ lines[0]|replace('&', 'and') }}", "AandB"),
    ],
)
def test_custom_html_keeps_the_html_its_author_wrote_in_an_expression(source, expected):
    assert _custom(source, lines=["A&B", "<i>"], text="A&B\n<i>") == expected


def test_custom_html_author_can_still_pass_a_value_through_as_html():
    assert _custom("{{ v|safe }}", v="<b>ok</b>") == "<b>ok</b>"
    assert _custom("{% autoescape false %}{{ v }}{% endautoescape %}", v="<b>ok</b>") == "<b>ok</b>"


def test_the_plain_text_part_of_a_custom_html_email_reads_as_typed():
    html = _custom("<p>{{ v }}</p>", v="A & B's <list>")

    assert html2text(html).strip() == "A & B's <list>"


# --- The layout ------------------------------------------------------------------------------------


def test_email_layout_shows_a_plain_string_body_as_text():
    html = EmailService().render(EmailTemplate(subject="s", header_text="h", message_top=VALUE, message_bottom=VALUE))

    assert VALUE not in html
    assert html.count(AS_TEXT) == 2


def test_platform_test_send_shows_the_typed_message_as_text(team, monkeypatch):  # noqa: F811
    outbox = Outbox()
    real = EmailService.__init__

    def init(self, *args, **kwargs):
        real(self, *args, **kwargs)
        self.sender = outbox

    monkeypatch.setattr(EmailService, "__init__", init)
    monkeypatch.setattr(EmailService, "_can_send", lambda self: True)

    res = team.client(WorkspaceRole.ADMIN).post("/api/platform/email/test", json={"email": "a@example.com", "message": VALUE})

    assert res.json()["success"], res.text
    assert AS_TEXT in outbox.sent[0][1]


def test_smtp_profile_test_email_fallback_shows_the_profile_name_as_text(monkeypatch):
    monkeypatch.setattr(EmailService, "_get_db_template", lambda *args: None)
    controller = SimpleNamespace(group=None, group_id=uuid.uuid4())

    _, html = SMTPProfilesController._render_notification_email(controller, SimpleNamespace(name=VALUE))

    assert VALUE not in html
    assert "&lt;img src=&quot;x&quot;&gt;" in html
