"""The ``text-list`` entry-type field: the schema, the value check and its limits, the AI schema and a round trip through the API."""

import pytest

from marvin.schemas.platform.entry_type_schema import EntryTypeSchemaDefinition, TextListFieldSchema
from marvin.services.ai.compose import entry_type_to_output_schema
from marvin.services.content_validator import ContentValidationError, validate_entry_content
from tests import _content_role_gates as gates

P = gates.P
workspace = gates.workspace  # fixture: a workspace with a signed-in user


def _schema(**extra) -> EntryTypeSchemaDefinition:
    return EntryTypeSchemaDefinition.model_validate({"fields": [{"key": "tags", "label": "Tags", "type": "text-list", **extra}]})


def test_a_text_list_is_part_of_the_schema_with_its_defaults():
    field = _schema().fields[0]
    assert isinstance(field, TextListFieldSchema)
    assert (field.min, field.max, field.max_length, field.unique) == (None, None, 100, True)


@pytest.mark.parametrize("value", [["a"], ["lining", "navy blue", "Luca Collection"], [], ["café", "日本語", "🧵 thread"], ["a" * 100]])
def test_a_list_of_short_texts_is_accepted(value):
    validate_entry_content(_schema(), {"tags": value})


def test_no_list_is_not_set_and_is_accepted_unless_required():
    validate_entry_content(_schema(), {"tags": None})
    with pytest.raises(ContentValidationError, match="Required field is missing or null"):
        validate_entry_content(_schema(required=True), {"tags": None})


@pytest.mark.parametrize("value", ["a, b", "a", 5, True, {"a": 1}])
def test_a_value_that_is_not_a_list_is_refused(value):
    with pytest.raises(ContentValidationError, match="Expected a list of texts"):
        validate_entry_content(_schema(), {"tags": value})


@pytest.mark.parametrize("value", [[1], [None], [["nested"]], [{"a": 1}], ["ok", 2]])
def test_an_item_that_is_not_text_is_refused(value):
    with pytest.raises(ContentValidationError, match="Each item must be text"):
        validate_entry_content(_schema(), {"tags": value})


@pytest.mark.parametrize("value", [[""], ["  "], [" a"], ["a "], ["a\nb"], ["a\r"], ["ok", ""]])
def test_an_empty_padded_or_multi_line_item_is_refused(value):
    with pytest.raises(ContentValidationError, match="one line of text"):
        validate_entry_content(_schema(), {"tags": value})


def test_an_item_over_the_length_limit_is_refused():
    with pytest.raises(ContentValidationError, match="longer than 100 characters"):
        validate_entry_content(_schema(), {"tags": ["a" * 101]})
    validate_entry_content(_schema(maxLength=5), {"tags": ["abcde"]})
    with pytest.raises(ContentValidationError, match="longer than 5 characters"):
        validate_entry_content(_schema(maxLength=5), {"tags": ["abcdef"]})


def test_the_same_item_twice_is_refused_whatever_its_capitals_unless_repeats_are_allowed():
    with pytest.raises(ContentValidationError, match="'Navy' is in the list twice"):
        validate_entry_content(_schema(), {"tags": ["navy", "Navy"]})
    with pytest.raises(ContentValidationError, match="twice"):
        validate_entry_content(_schema(), {"tags": ["Straße", "STRASSE"]})
    validate_entry_content(_schema(unique=False), {"tags": ["navy", "Navy", "navy"]})


def test_the_item_count_limits_hold():
    schema = _schema(min=2, max=3)
    validate_entry_content(schema, {"tags": ["a", "b"]})
    validate_entry_content(schema, {"tags": ["a", "b", "c"]})
    with pytest.raises(ContentValidationError, match="Needs at least 2 items"):
        validate_entry_content(schema, {"tags": ["a"]})
    with pytest.raises(ContentValidationError, match="Takes at most 3 items"):
        validate_entry_content(schema, {"tags": ["a", "b", "c", "d"]})
    with pytest.raises(ContentValidationError, match="Takes at most 1 item$"):
        validate_entry_content(_schema(max=1), {"tags": ["a", "b"]})


def test_the_settings_must_make_sense():
    with pytest.raises(ValueError, match="most items"):
        _schema(min=3, max=2)
    for bad in ({"min": -1}, {"max": 0}, {"maxLength": 0}, {"maxLength": 1001}):
        with pytest.raises(ValueError):
            _schema(**bad)


def test_a_default_must_be_a_list_of_non_empty_texts():
    assert _schema(defaultValue=["a", "b"]).fields[0].default_value == ["a", "b"]
    assert _schema(defaultValue=[]).fields[0].default_value == []
    for bad in ("a", ["a", ""], ["a", 1], [" "]):
        with pytest.raises(ValueError, match="default"):
            _schema(defaultValue=bad)


def test_the_ai_gets_an_array_of_strings_with_the_limits_in_words():
    out = entry_type_to_output_schema(_schema(max=5, min=1), "Card")["properties"]["tags"]
    assert out["type"] == "array"
    assert out["items"] == {"type": "string"}
    for words in ("at most 5 items", "at least 1", "at most 100 characters", "no repeats"):
        assert words in out["description"]
    assert "no repeats" not in entry_type_to_output_schema(_schema(unique=False), "Card")["properties"]["tags"]["description"]


def test_an_entry_type_with_a_text_list_saves_and_checks_entries_through_the_api(workspace):
    client = gates._sign_in(workspace, gates.AD)
    made = client.post(
        f"{P}/entry-types", json={"name": "Tagged", "schemaJson": {"fields": [{"key": "tags", "label": "Tags", "type": "text-list", "max": 3}]}}
    )
    assert made.status_code in (200, 201), made.text
    field = made.json()["schemaJson"]["fields"][0]
    assert (field["type"], field["max"]) == ("text-list", 3)
    type_id = made.json()["id"]
    ok = client.post(f"{P}/entries", json={"entry_type_id": type_id, "title": "A", "data_json": {"tags": ["navy", "lining, silk"]}})
    assert ok.status_code in (200, 201), ok.text
    assert ok.json()["dataJson"]["tags"] == ["navy", "lining, silk"]  # an item may hold a comma
    too_many = client.post(f"{P}/entries", json={"entry_type_id": type_id, "title": "B", "data_json": {"tags": ["a", "b", "c", "d"]}})
    assert too_many.status_code in (400, 422), too_many.text
    assert "at most 3" in too_many.text
    twice = client.post(f"{P}/entries", json={"entry_type_id": type_id, "title": "C", "data_json": {"tags": ["a", "A"]}})
    assert twice.status_code in (400, 422), twice.text
