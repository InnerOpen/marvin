"""The ``location`` entry-type field: a place as ``{"lat", "lng"}`` in degrees with an optional one-line name, the AI leaving it alone, and a round
trip through the API."""

import pytest

from marvin.schemas.platform.entry_type_schema import EntryTypeSchemaDefinition, LocationFieldSchema
from marvin.services.ai.compose import entry_type_to_output_schema
from marvin.services.content_validator import ContentValidationError, validate_entry_content
from marvin.services.places import place_problem
from tests import _content_role_gates as gates

P = gates.P
workspace = gates.workspace  # fixture: a workspace with a signed-in user


def _schema(**extra) -> EntryTypeSchemaDefinition:
    return EntryTypeSchemaDefinition.model_validate({"fields": [{"key": "where", "label": "Where", "type": "location", **extra}]})


def test_a_location_is_part_of_the_schema():
    assert isinstance(_schema().fields[0], LocationFieldSchema)


@pytest.mark.parametrize(
    "value",
    [
        {"lat": 40.7128, "lng": -74.006},
        {"lat": 0, "lng": 0},
        {"lat": -90, "lng": 180},
        {"lat": 90.0, "lng": -180.0},
        {"lat": 51.5, "lng": -0.12, "name": "London"},
        {"lat": 1, "lng": 2, "name": "x" * 200},
    ],
)
def test_a_place_is_accepted(value):
    validate_entry_content(_schema(), {"where": value})


def test_no_place_is_not_set_and_is_accepted_unless_required():
    validate_entry_content(_schema(), {"where": None})
    with pytest.raises(ContentValidationError, match="Required field is missing or null"):
        validate_entry_content(_schema(required=True), {"where": None})


@pytest.mark.parametrize("value", ["40.7,-74", [40.7, -74.0], 5, True, "", {}])
def test_only_an_object_is_a_place(value):
    with pytest.raises(ContentValidationError, match="Expected a place|needs both lat and lng"):
        validate_entry_content(_schema(), {"where": value})


@pytest.mark.parametrize("value", [{"lat": 10}, {"lng": 10}, {"lat": None, "lng": 1}, {"lat": 1, "lng": None}])
def test_both_coordinates_are_needed(value):
    with pytest.raises(ContentValidationError):
        validate_entry_content(_schema(), {"where": value})


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ({"lat": 90.0001, "lng": 0}, "Latitude is from -90 to 90"),
        ({"lat": -91, "lng": 0}, "Latitude is from -90 to 90"),
        ({"lat": 0, "lng": 180.5}, "Longitude is from -180 to 180"),
        ({"lat": 0, "lng": -181}, "Longitude is from -180 to 180"),
        ({"lat": "40.7", "lng": 0}, "Latitude must be a number"),
        ({"lat": 0, "lng": "5"}, "Longitude must be a number"),
        ({"lat": True, "lng": 0}, "Latitude must be a number"),
        ({"lat": float("nan"), "lng": 0}, "Latitude must be a finite number"),
        ({"lat": 0, "lng": float("inf")}, "Longitude must be a finite number"),
    ],
)
def test_coordinates_must_be_degrees_in_range(value, message):
    with pytest.raises(ContentValidationError, match=message):
        validate_entry_content(_schema(), {"where": value})


@pytest.mark.parametrize("name", ["", " London", "London ", "Lon\ndon", "a\rb", 5, None, "x" * 201])
def test_a_name_is_one_tidy_line(name):
    with pytest.raises(ContentValidationError):
        validate_entry_content(_schema(), {"where": {"lat": 1, "lng": 2, "name": name}})


def test_nothing_else_belongs_in_a_place():
    with pytest.raises(ContentValidationError, match="only lat, lng and name, not altitude"):
        validate_entry_content(_schema(), {"where": {"lat": 1, "lng": 2, "altitude": 5}})


def test_a_default_must_be_a_place():
    assert _schema(defaultValue={"lat": 1, "lng": 2}).fields[0].default_value == {"lat": 1, "lng": 2}
    for bad in ("here", {"lat": 91, "lng": 0}, {"lat": 1}):
        with pytest.raises(ValueError, match="not a place"):
            _schema(defaultValue=bad)


def test_place_problem_says_nothing_for_a_good_place():
    assert place_problem({"lat": 1, "lng": 2}) is None
    assert "Expected a place" in place_problem("x")


def test_the_ai_is_not_asked_to_make_up_coordinates():
    schema = EntryTypeSchemaDefinition.model_validate(
        {"fields": [{"key": "where", "label": "Where", "type": "location"}, {"key": "note", "label": "Note", "type": "text"}]}
    )
    props = entry_type_to_output_schema(schema, "Shelf")["properties"]
    assert "where" not in props
    assert "note" in props


def test_an_entry_type_with_a_location_saves_and_checks_entries_through_the_api(workspace):
    client = gates._sign_in(workspace, gates.AD)
    made = client.post(f"{P}/entry-types", json={"name": "Shop", "schemaJson": {"fields": [{"key": "where", "label": "Where", "type": "location"}]}})
    assert made.status_code in (200, 201), made.text
    assert made.json()["schemaJson"]["fields"][0]["type"] == "location"
    type_id = made.json()["id"]
    place = {"lat": 40.7128, "lng": -74.006, "name": "Studio"}
    ok = client.post(f"{P}/entries", json={"entry_type_id": type_id, "title": "Main", "data_json": {"where": place}})
    assert ok.status_code in (200, 201), ok.text
    assert ok.json()["dataJson"]["where"] == place
    off_map = client.post(f"{P}/entries", json={"entry_type_id": type_id, "title": "Far", "data_json": {"where": {"lat": 100, "lng": 0}}})
    assert off_map.status_code in (400, 422), off_map.text
    assert "Latitude is from -90 to 90" in off_map.text
