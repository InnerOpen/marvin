"""The ``duration`` entry-type field: a number of seconds, its limits, the AI schema and a round trip through the API."""

import math

import pytest

from marvin.schemas.platform.entry_type_schema import DurationFieldSchema, EntryTypeSchemaDefinition
from marvin.services.ai.compose import entry_type_to_output_schema
from marvin.services.content_validator import ContentValidationError, validate_entry_content
from tests import _content_role_gates as gates

P = gates.P
workspace = gates.workspace  # fixture: a workspace with a signed-in user


def _schema(**extra) -> EntryTypeSchemaDefinition:
    return EntryTypeSchemaDefinition.model_validate({"fields": [{"key": "length", "label": "Length", "type": "duration", **extra}]})


def test_a_duration_is_part_of_the_schema():
    field = _schema().fields[0]
    assert isinstance(field, DurationFieldSchema)
    assert (field.min, field.max) == (None, None)


@pytest.mark.parametrize("value", [0, 1, 90, 1.5, 3723.25, 86400, 10**7])
def test_a_number_of_seconds_is_accepted(value):
    validate_entry_content(_schema(), {"length": value})


def test_no_duration_is_not_set_and_is_accepted_unless_required():
    validate_entry_content(_schema(), {"length": None})
    with pytest.raises(ContentValidationError, match="Required field is missing or null"):
        validate_entry_content(_schema(required=True), {"length": None})


@pytest.mark.parametrize("value", ["90", "1:30", "", True, False, [90], {"s": 90}])
def test_anything_that_is_not_a_number_is_refused(value):
    with pytest.raises(ContentValidationError, match="Expected a number of seconds"):
        validate_entry_content(_schema(), {"length": value})


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_not_a_number_and_infinity_are_refused(value):
    with pytest.raises(ContentValidationError, match="not infinity or not-a-number"):
        validate_entry_content(_schema(), {"length": value})


@pytest.mark.parametrize("value", [-1, -0.001])
def test_a_negative_time_is_refused(value):
    with pytest.raises(ContentValidationError, match="cannot be negative"):
        validate_entry_content(_schema(), {"length": value})


def test_the_shortest_and_longest_hold():
    schema = _schema(min=10, max=60.5)
    validate_entry_content(schema, {"length": 10})
    validate_entry_content(schema, {"length": 60.5})
    with pytest.raises(ContentValidationError, match="At least 10 seconds"):
        validate_entry_content(schema, {"length": 9.99})
    with pytest.raises(ContentValidationError, match="At most 60.5 seconds"):
        validate_entry_content(schema, {"length": 61})


def test_the_settings_must_make_sense():
    with pytest.raises(ValueError, match="longest"):
        _schema(min=30, max=10)
    for bad in ({"min": -1}, {"max": 0}):
        with pytest.raises(ValueError):
            _schema(**bad)


def test_a_default_must_be_a_number_of_seconds():
    assert _schema(defaultValue=90).fields[0].default_value == 90
    assert _schema(defaultValue=0).fields[0].default_value == 0
    for bad in ("1:30", -1, True, math.nan, math.inf):
        with pytest.raises(ValueError, match="number of seconds"):
            _schema(defaultValue=bad)


def test_the_ai_is_asked_for_seconds_as_a_number():
    out = entry_type_to_output_schema(_schema(), "Clip")["properties"]["length"]
    assert out["type"] == "number"
    assert "seconds" in out["description"]


def test_an_entry_type_with_a_duration_saves_and_checks_entries_through_the_api(workspace):
    client = gates._sign_in(workspace, gates.AD)
    made = client.post(
        f"{P}/entry-types", json={"name": "Clip", "schemaJson": {"fields": [{"key": "length", "label": "Length", "type": "duration", "max": 600}]}}
    )
    assert made.status_code in (200, 201), made.text
    assert made.json()["schemaJson"]["fields"][0]["type"] == "duration"
    type_id = made.json()["id"]
    ok = client.post(f"{P}/entries", json={"entry_type_id": type_id, "title": "Intro", "data_json": {"length": 90.5}})
    assert ok.status_code in (200, 201), ok.text
    assert ok.json()["dataJson"]["length"] == 90.5
    too_long = client.post(f"{P}/entries", json={"entry_type_id": type_id, "title": "Long", "data_json": {"length": 601}})
    assert too_long.status_code in (400, 422), too_long.text
    assert "At most 600 seconds" in too_long.text
    as_text = client.post(f"{P}/entries", json={"entry_type_id": type_id, "title": "Text", "data_json": {"length": "1:30"}})
    assert as_text.status_code in (400, 422), as_text.text
