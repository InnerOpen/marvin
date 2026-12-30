"""The ``color-list`` entry-type field (a palette): a list of ``#rrggbb`` colors, its count limits, repeats, the AI schema and a round trip
through the API. Also the color pattern's end: a trailing newline is not a color."""

import pytest

from marvin.schemas.platform.entry_type_schema import ColorListFieldSchema, EntryTypeSchemaDefinition
from marvin.services.ai.compose import entry_type_to_output_schema
from marvin.services.content_validator import ContentValidationError, validate_entry_content
from tests import _content_role_gates as gates

P = gates.P
workspace = gates.workspace  # fixture: a workspace with a signed-in user


def _schema(type_="color-list", **extra) -> EntryTypeSchemaDefinition:
    return EntryTypeSchemaDefinition.model_validate({"fields": [{"key": "palette", "label": "Palette", "type": type_, **extra}]})


def test_a_color_list_is_part_of_the_schema_and_refuses_repeats_by_default():
    field = _schema().fields[0]
    assert isinstance(field, ColorListFieldSchema)
    assert field.unique is True


@pytest.mark.parametrize("value", [[], ["#1f6feb"], ["#1F6FEB", "#000000", "#ffffff"]])
def test_a_list_of_colors_is_accepted(value):
    validate_entry_content(_schema(), {"palette": value})


def test_no_palette_is_not_set_and_is_accepted_unless_required():
    validate_entry_content(_schema(), {"palette": None})
    with pytest.raises(ContentValidationError, match="Required field is missing or null"):
        validate_entry_content(_schema(required=True), {"palette": None})


@pytest.mark.parametrize("bad", ["red", "#fff", "1f6feb", "#1f6febb", "#gggggg", "", " #1f6feb", "#1f6feb ", "#1f6feb\n", "rgb(1,2,3)"])
def test_an_item_that_is_not_rrggbb_is_refused(bad):
    with pytest.raises(ContentValidationError, match="is not a color"):
        validate_entry_content(_schema(), {"palette": ["#000000", bad]})


@pytest.mark.parametrize("bad", [5, None, True, ["#000000"], {"c": "#000000"}])
def test_an_item_must_be_text(bad):
    with pytest.raises(ContentValidationError, match="must be text"):
        validate_entry_content(_schema(), {"palette": [bad]})


@pytest.mark.parametrize("value", ["#1f6feb", {"a": 1}, 5, True])
def test_the_value_must_be_a_list(value):
    with pytest.raises(ContentValidationError, match="Expected a list of colors"):
        validate_entry_content(_schema(), {"palette": value})


def test_the_same_color_twice_is_refused_even_in_another_case_unless_repeats_are_allowed():
    with pytest.raises(ContentValidationError, match="in the palette twice"):
        validate_entry_content(_schema(), {"palette": ["#1f6feb", "#1F6FEB"]})
    validate_entry_content(_schema(unique=False), {"palette": ["#1f6feb", "#1F6FEB", "#1f6feb"]})


def test_the_count_limits_are_enforced():
    limited = _schema(min=2, max=3)
    validate_entry_content(limited, {"palette": ["#000000", "#111111"]})
    validate_entry_content(limited, {"palette": ["#000000", "#111111", "#222222"]})
    with pytest.raises(ContentValidationError, match="Needs at least 2 colors"):
        validate_entry_content(limited, {"palette": ["#000000"]})
    with pytest.raises(ContentValidationError, match="Takes at most 3 colors"):
        validate_entry_content(limited, {"palette": ["#000000", "#111111", "#222222", "#333333"]})
    with pytest.raises(ContentValidationError, match="Needs at least 1 color$"):
        validate_entry_content(_schema(min=1), {"palette": []})


def test_the_limits_must_make_sense():
    with pytest.raises(ValueError, match="most colors must not be fewer"):
        _schema(min=5, max=2)
    for bad in ({"min": -1}, {"max": 0}):
        with pytest.raises(ValueError):
            _schema(**bad)


def test_a_default_must_be_a_list_of_colors():
    assert _schema(defaultValue=["#000000", "#ffffff"]).fields[0].default_value == ["#000000", "#ffffff"]
    for bad in ("#000000", ["red"], [5], ["#000000\n"]):
        with pytest.raises(ValueError, match="palette's default"):
            _schema(defaultValue=bad)


def test_the_ai_is_asked_for_a_plain_list_and_told_the_rules():
    out = entry_type_to_output_schema(_schema(min=2, max=5), "Brand")["properties"]["palette"]
    assert out["type"] == "array" and out["items"] == {"type": "string"}
    for part in ("#rrggbb", "at most 5 colors", "at least 2", "no repeats"):
        assert part in out["description"]


@pytest.mark.parametrize("type_", ["color", "color-list"])
def test_a_trailing_newline_is_not_a_color(type_):
    bad = "#1f6feb\n"
    value = bad if type_ == "color" else [bad]
    with pytest.raises(ContentValidationError, match="Not a color|is not a color"):
        validate_entry_content(_schema(type_), {"palette": value})


def test_a_color_field_default_with_a_trailing_newline_is_refused():
    with pytest.raises(ValueError, match="default must be #rrggbb"):
        _schema("color", defaultValue="#1f6feb\n")


def test_an_entry_type_with_a_palette_saves_and_checks_entries_through_the_api(workspace):
    client = gates._sign_in(workspace, gates.AD)
    made = client.post(
        f"{P}/entry-types", json={"name": "Brand", "schemaJson": {"fields": [{"key": "palette", "label": "Palette", "type": "color-list", "max": 3}]}}
    )
    assert made.status_code in (200, 201), made.text
    assert made.json()["schemaJson"]["fields"][0]["type"] == "color-list"
    type_id = made.json()["id"]
    ok = client.post(f"{P}/entries", json={"entry_type_id": type_id, "title": "Ours", "data_json": {"palette": ["#1f6feb", "#ffffff"]}})
    assert ok.status_code in (200, 201), ok.text
    assert ok.json()["dataJson"]["palette"] == ["#1f6feb", "#ffffff"]
    too_many = client.post(f"{P}/entries", json={"entry_type_id": type_id, "title": "Over", "data_json": {"palette": ["#000000"] * 4}})
    assert too_many.status_code in (400, 422), too_many.text
    not_color = client.post(f"{P}/entries", json={"entry_type_id": type_id, "title": "Bad", "data_json": {"palette": ["blue"]}})
    assert not_color.status_code in (400, 422), not_color.text
    assert "not a color" in not_color.text
