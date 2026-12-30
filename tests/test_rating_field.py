"""The ``rating`` entry-type field: whole stars from 1 to the field's number, its settings, the AI schema and a round trip through the API."""

import pytest

from marvin.schemas.platform.entry_type_schema import EntryTypeSchemaDefinition, RatingFieldSchema
from marvin.services.ai.compose import entry_type_to_output_schema
from marvin.services.content_validator import ContentValidationError, validate_entry_content
from tests import _content_role_gates as gates

P = gates.P
workspace = gates.workspace  # fixture: a workspace with a signed-in user


def _schema(**extra) -> EntryTypeSchemaDefinition:
    return EntryTypeSchemaDefinition.model_validate({"fields": [{"key": "stars", "label": "Stars", "type": "rating", **extra}]})


def test_a_rating_is_part_of_the_schema_with_five_stars_by_default():
    field = _schema().fields[0]
    assert isinstance(field, RatingFieldSchema)
    assert field.max == 5


@pytest.mark.parametrize("value", [1, 2, 3, 4, 5])
def test_one_to_five_is_accepted_by_default(value):
    validate_entry_content(_schema(), {"stars": value})


def test_no_rating_is_not_set_and_is_accepted_unless_required():
    validate_entry_content(_schema(), {"stars": None})
    with pytest.raises(ContentValidationError, match="Required field is missing or null"):
        validate_entry_content(_schema(required=True), {"stars": None})


@pytest.mark.parametrize("value", [0, 6, -1, 100])
def test_a_number_outside_one_to_the_stars_is_refused(value):
    with pytest.raises(ContentValidationError, match="A rating is from 1 to 5"):
        validate_entry_content(_schema(), {"stars": value})


@pytest.mark.parametrize("value", [3.5, 3.0, "3", True, False, [3], {"n": 3}, ""])
def test_only_a_whole_number_is_a_rating(value):
    with pytest.raises(ContentValidationError, match="Expected a whole number from 1 to 5"):
        validate_entry_content(_schema(), {"stars": value})


def test_the_number_of_stars_is_the_fields_to_set():
    ten = _schema(max=10)
    validate_entry_content(ten, {"stars": 10})
    with pytest.raises(ContentValidationError, match="A rating is from 1 to 10, not 11"):
        validate_entry_content(ten, {"stars": 11})
    three = _schema(max=3)
    with pytest.raises(ContentValidationError, match="A rating is from 1 to 3, not 4"):
        validate_entry_content(three, {"stars": 4})


@pytest.mark.parametrize("bad", [1, 11, 0, -5])
def test_the_number_of_stars_must_be_2_to_10(bad):
    with pytest.raises(ValueError):
        _schema(max=bad)


def test_a_default_must_be_a_rating_within_the_stars():
    assert _schema(defaultValue=3).fields[0].default_value == 3
    assert _schema(max=10, defaultValue=9).fields[0].default_value == 9
    for bad, extra in ((0, {}), (6, {}), (2.5, {}), ("3", {}), (True, {}), (4, {"max": 3})):
        with pytest.raises(ValueError, match="rating's default"):
            _schema(defaultValue=bad, **extra)


def test_the_ai_is_asked_for_a_whole_number_of_stars():
    out = entry_type_to_output_schema(_schema(max=7), "Review")["properties"]["stars"]
    assert out["type"] == "integer"
    assert "from 1 to 7" in out["description"]


def test_an_entry_type_with_a_rating_saves_and_checks_entries_through_the_api(workspace):
    client = gates._sign_in(workspace, gates.AD)
    made = client.post(
        f"{P}/entry-types", json={"name": "Review", "schemaJson": {"fields": [{"key": "stars", "label": "Stars", "type": "rating", "max": 4}]}}
    )
    assert made.status_code in (200, 201), made.text
    field = made.json()["schemaJson"]["fields"][0]
    assert (field["type"], field["max"]) == ("rating", 4)
    type_id = made.json()["id"]
    ok = client.post(f"{P}/entries", json={"entry_type_id": type_id, "title": "Good", "data_json": {"stars": 4}})
    assert ok.status_code in (200, 201), ok.text
    assert ok.json()["dataJson"]["stars"] == 4
    too_many = client.post(f"{P}/entries", json={"entry_type_id": type_id, "title": "Over", "data_json": {"stars": 5}})
    assert too_many.status_code in (400, 422), too_many.text
    assert "from 1 to 4" in too_many.text
    as_text = client.post(f"{P}/entries", json={"entry_type_id": type_id, "title": "Text", "data_json": {"stars": "3"}})
    assert as_text.status_code in (400, 422), as_text.text
