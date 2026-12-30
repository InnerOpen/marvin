"""The ``url`` (Link) and ``email`` entry-type fields: what each accepts, the schema, the value check, the AI map and an API round trip."""

import pytest

from marvin.schemas.platform.entry_type_schema import EmailFieldSchema, EntryTypeSchemaDefinition, UrlFieldSchema
from marvin.services.ai.compose import entry_type_to_output_schema
from marvin.services.content_validator import ContentValidationError, validate_entry_content
from marvin.services.link_text import email_problem, link_problem
from tests import _content_role_gates as gates

P = gates.P
workspace = gates.workspace  # fixture: a workspace with a signed-in user

LINKS = [
    "https://example.com",
    "http://example.com/a/b?c=d#e",
    "HTTPS://Example.COM:8443/path",
    "https://sub.example.co.uk/a%20b",
    "https://192.168.1.10/status",
    "/",
    "/about",
    "/projects/2026/lining?tab=notes#top",
]
NOT_LINKS = [
    "",
    "example.com",
    "www.example.com",
    "//example.com/x",
    "https://",
    "https:///nohost",
    "http:/example.com",
    "javascript:alert(1)",
    "data:text/html,<b>x</b>",
    "ftp://example.com/file",
    "mailto:a@b.co",
    "file:///etc/passwd",
    "../up",
    "about",
    "https://exa mple.com",
    " https://example.com",
    "https://example.com ",
    "https://example.com/\n",
    "/a b",
    "https://example.com/" + "x" * 2100,
]
EMAILS = ["name@example.com", "first.last+tag@sub.example.co.uk", "A@B.CO", "o'brien@example.org", "user@xn--bcher-kva.example"]
NOT_EMAILS = [
    "",
    "name",
    "name@",
    "@example.com",
    "name@example",
    "name@@example.com",
    "na me@example.com",
    " name@example.com",
    "name@example.com ",
    "a@b@c.com",
    "name@exa mple.com",
]


def _schema(kind: str, **extra) -> EntryTypeSchemaDefinition:
    return EntryTypeSchemaDefinition.model_validate({"fields": [{"key": "f", "label": "F", "type": kind, **extra}]})


@pytest.mark.parametrize("text", LINKS)
def test_a_web_address_or_a_path_on_the_site_is_a_link(text):
    assert link_problem(text) is None


@pytest.mark.parametrize("text", NOT_LINKS)
def test_anything_else_is_not_a_link(text):
    assert link_problem(text)


@pytest.mark.parametrize("text", EMAILS)
def test_an_address_is_an_email(text):
    assert email_problem(text) is None


@pytest.mark.parametrize("text", NOT_EMAILS)
def test_anything_else_is_not_an_email(text):
    assert email_problem(text)


def test_both_are_part_of_the_schema():
    assert isinstance(_schema("url").fields[0], UrlFieldSchema)
    assert isinstance(_schema("email").fields[0], EmailFieldSchema)


@pytest.mark.parametrize(("kind", "values"), [("url", LINKS), ("email", EMAILS)])
def test_valid_values_are_accepted(kind, values):
    for value in values:
        validate_entry_content(_schema(kind), {"f": value})


@pytest.mark.parametrize("kind", ["url", "email"])
@pytest.mark.parametrize("value", ["", "   ", None])
def test_nothing_is_not_set_and_is_accepted_unless_required(kind, value):
    validate_entry_content(_schema(kind), {"f": value})


@pytest.mark.parametrize("kind", ["url", "email"])
def test_a_required_one_must_not_be_null(kind):
    with pytest.raises(ContentValidationError, match="Required field is missing or null"):
        validate_entry_content(_schema(kind, required=True), {"f": None})


@pytest.mark.parametrize(
    ("kind", "value", "message"),
    [
        ("url", "example.com", "Not a link"),
        ("url", "javascript:alert(1)", "Not a link"),
        ("url", "//evil.example/x", "Not a link"),
        ("email", "name", "Not an email address"),
        ("email", "a@b@c.com", "Not an email address"),
    ],
)
def test_a_wrong_value_is_refused_with_what_to_use(kind, value, message):
    with pytest.raises(ContentValidationError, match=message):
        validate_entry_content(_schema(kind), {"f": value})


@pytest.mark.parametrize("kind", ["url", "email"])
@pytest.mark.parametrize("value", [123, True, ["https://example.com"], {"u": "x"}])
def test_a_value_that_is_not_text_is_refused(kind, value):
    with pytest.raises(ContentValidationError, match="Expected"):
        validate_entry_content(_schema(kind), {"f": value})


def test_defaults_must_be_valid_or_empty():
    assert _schema("url", defaultValue="/about").fields[0].default_value == "/about"
    assert _schema("email", defaultValue="a@example.com").fields[0].default_value == "a@example.com"
    assert _schema("url", defaultValue="").fields[0].default_value == ""
    with pytest.raises(ValueError, match="link's default"):
        _schema("url", defaultValue="nope")
    with pytest.raises(ValueError, match="email field's default"):
        _schema("email", defaultValue="nope")


def test_the_ai_is_told_never_to_invent_one():
    out = entry_type_to_output_schema(
        EntryTypeSchemaDefinition.model_validate(
            {"fields": [{"key": "site", "label": "Site", "type": "url"}, {"key": "mail", "label": "Mail", "type": "email"}]}
        ),
        "Contact",
    )["properties"]
    assert "never invented" in out["site"]["description"]
    assert "never invented" in out["mail"]["description"]


def test_entry_types_with_both_fields_save_and_check_entries_through_the_api(workspace):
    client = gates._sign_in(workspace, gates.AD)
    fields = [{"key": "site", "label": "Site", "type": "url"}, {"key": "mail", "label": "Mail", "type": "email"}]
    made = client.post(f"{P}/entry-types", json={"name": "Contact card", "schemaJson": {"fields": fields}})
    assert made.status_code in (200, 201), made.text
    assert [f["type"] for f in made.json()["schemaJson"]["fields"]] == ["url", "email"]
    type_id = made.json()["id"]
    ok = client.post(
        f"{P}/entries", json={"entry_type_id": type_id, "title": "Ada", "data_json": {"site": "https://example.com/ada", "mail": "ada@example.com"}}
    )
    assert ok.status_code in (200, 201), ok.text
    assert ok.json()["dataJson"] == {"site": "https://example.com/ada", "mail": "ada@example.com"}
    bad_link = client.post(f"{P}/entries", json={"entry_type_id": type_id, "title": "B", "data_json": {"site": "javascript:alert(1)"}})
    assert bad_link.status_code in (400, 422), bad_link.text
    assert "Not a link" in bad_link.text
    bad_mail = client.post(f"{P}/entries", json={"entry_type_id": type_id, "title": "C", "data_json": {"mail": "ada"}})
    assert bad_mail.status_code in (400, 422), bad_mail.text
    assert "Not an email address" in bad_mail.text
