"""The ``color`` entry-type field: the schema, the value check, the AI schema map and a round trip through the API."""

import pytest

from marvin.schemas.platform.entry_type_schema import ColorFieldSchema, EntryTypeSchemaDefinition
from marvin.services.ai.compose import entry_type_to_output_schema
from marvin.services.content_validator import ContentValidationError, validate_entry_content
from tests import _content_role_gates as gates

P = gates.P
workspace = gates.workspace  # fixture: a workspace with a signed-in user


def _schema(**extra) -> EntryTypeSchemaDefinition:
    return EntryTypeSchemaDefinition.model_validate({"fields": [{"key": "shade", "label": "Shade", "type": "color", **extra}]})


def test_a_color_field_is_part_of_the_schema():
    field = _schema().fields[0]
    assert isinstance(field, ColorFieldSchema)
    assert (field.type, field.key, field.required) == ("color", "shade", False)


@pytest.mark.parametrize("value", ["#1f6feb", "#1F6FEB", "#000000", "#ffffff", "#aBc123"])
def test_a_hex_color_in_either_case_is_accepted(value):
    validate_entry_content(_schema(), {"shade": value})


@pytest.mark.parametrize("value", ["", "   ", None])
def test_no_color_is_not_set_and_is_accepted_unless_required(value):
    validate_entry_content(_schema(), {"shade": value})


def test_a_required_color_must_not_be_null():
    with pytest.raises(ContentValidationError, match="Required field is missing or null"):
        validate_entry_content(_schema(required=True), {"shade": None})


@pytest.mark.parametrize("value", ["navy", "#fff", "1f6feb", "#1f6fe", "#1f6febb", "#12345g", "rgb(1,2,3)", "# 1f6feb", "#1f6feb "])
def test_anything_but_six_hex_digits_is_refused_with_the_format_in_the_message(value):
    with pytest.raises(ContentValidationError, match=r"Use #rrggbb"):
        validate_entry_content(_schema(), {"shade": value})


@pytest.mark.parametrize("value", [123, True, ["#1f6feb"], {"hex": "#1f6feb"}])
def test_a_value_that_is_not_text_is_refused(value):
    with pytest.raises(ContentValidationError, match="Expected a color"):
        validate_entry_content(_schema(), {"shade": value})


def test_a_default_must_be_a_color_or_empty():
    assert _schema(defaultValue="#336699").fields[0].default_value == "#336699"
    assert _schema(defaultValue="").fields[0].default_value == ""
    with pytest.raises(ValueError, match="#rrggbb"):
        _schema(defaultValue="blue")


def test_the_ai_is_told_the_format():
    out = entry_type_to_output_schema(_schema(), "Swatch")
    shade = out["properties"]["shade"]
    assert shade["type"] == "string"
    assert "#rrggbb" in shade["description"]


def test_an_entry_type_with_a_color_field_saves_and_checks_entries_through_the_api(workspace):
    client = gates._sign_in(workspace, gates.AD)
    made = client.post(f"{P}/entry-types", json={"name": "Swatch", "schemaJson": {"fields": [{"key": "shade", "label": "Shade", "type": "color"}]}})
    assert made.status_code in (200, 201), made.text
    assert made.json()["schemaJson"]["fields"][0]["type"] == "color"
    type_id = made.json()["id"]
    ok = client.post(f"{P}/entries", json={"entry_type_id": type_id, "title": "Navy", "data_json": {"shade": "#1f3a5f"}})
    assert ok.status_code in (200, 201), ok.text
    assert ok.json()["dataJson"]["shade"] == "#1f3a5f"
    bad = client.post(f"{P}/entries", json={"entry_type_id": type_id, "title": "Bad", "data_json": {"shade": "navy"}})
    assert bad.status_code in (400, 422), bad.text
    assert "#rrggbb" in bad.text
