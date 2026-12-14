"""The email layout treats its one-line fields as text; only message blocks marked as HTML are HTML."""

import time
from html.parser import HTMLParser
from pathlib import Path

import pytest
from markupsafe import Markup

from marvin.services import alerting
from marvin.services.email import email_service
from marvin.services.email.email_service import EmailService, EmailTemplate

TEMPLATES = Path(email_service.__file__).parent / "templates"
BRAND = {"product_name": "Acme & Co", "footer_text": "From <Acme>", "accent_color": "#123456"}


@pytest.mark.parametrize("layout", ["default.html", "branded.html"])
def test_one_line_fields_are_text_and_message_blocks_are_html(layout):
    html = EmailTemplate(
        subject="<i>subject</i>",
        header_text="<b>heading</b>",
        message_top=Markup("<p>top <strong>kept</strong></p>"),
        message_bottom=Markup("bottom<br>kept"),
        button_text="<u>press</u>",
        button_link='https://app.example/x?a=1&b="2"',
        workspace_name="<s>shop</s>",
    ).render_html(TEMPLATES / layout, BRAND)

    for tag in ("<i>", "<b>", "<u>", "<s>", "<Acme>"):
        assert tag not in html, tag
    assert "&lt;b&gt;heading&lt;/b&gt;" in html
    assert 'href="https://app.example/x?a=1&amp;b=&#34;2&#34;"' in html
    assert "<p>top <strong>kept</strong></p>" in html and "bottom<br>kept" in html
    assert "Acme &amp; Co" in html


def test_an_alert_email_is_escaped_once():
    message = alerting.AlertMessage(title="Stock <low> & falling", summary="A & B", reason="because", link="https://app.example/a")

    html = EmailTemplate.render_html(alerting._email_template(message), TEMPLATES / "default.html", BRAND)

    assert "Stock &lt;low&gt; &amp; falling" in html and "A &amp; B" in html
    assert "&amp;amp;" not in html and "&amp;lt;" not in html


def test_the_built_in_password_email_shows_the_username_as_text(monkeypatch):
    sent = []
    service = EmailService(sender=type("Sender", (), {"send": lambda self, to, subject, html: sent.append(html) or True})())
    monkeypatch.setattr(service, "_get_db_template", lambda *args: None)
    monkeypatch.setattr(service, "_can_send", lambda: True)

    assert service.send_forgot_password("a@t.test", "https://app.example/reset", username="<b>ada</b>")

    assert "&lt;b&gt;ada&lt;/b&gt;" in sent[0] and "<b>ada</b>" not in sent[0]


def _anchors(html: str) -> list[dict]:
    found: list[dict] = []
    parser = HTMLParser()
    parser.handle_starttag = lambda tag, attrs: found.append(dict(attrs)) if tag == "a" else None
    parser.feed(html)
    return found


@pytest.mark.parametrize(
    "text",
    [
        '[x](https://a.example/"/title="added)',
        "[x](https://a.example/https://b.example/title=added)",
        'https://a.example/"title="added',
    ],
)
def test_a_link_in_the_body_carries_an_address_and_nothing_else(text):
    anchors = _anchors(EmailService._markdown_to_html(text))

    assert anchors and all(list(attributes) == ["href"] for attributes in anchors)


def test_a_quoted_address_in_the_body_stays_as_it_was_written():
    html = EmailService._markdown_to_html('Open "https://a.example/x" or https://a.example/y" now')

    assert [a["href"] for a in _anchors(html)] == ["https://a.example/y"]
    assert "&quot;https://a.example/x&quot;" in html


def test_a_long_run_of_open_brackets_is_converted_quickly():
    started = time.perf_counter()

    EmailService._markdown_to_html("[" * 50_000)

    assert time.perf_counter() - started < 2.0
