"""A ``number`` field's optional ``unit``: a label shown after the number (mm, kg, %). The value stays a plain number."""

import pytest

from marvin.schemas.platform.entry_type_schema import EntryTypeSchemaDefinition
from marvin.services.ai.compose import entry_type_to_output_schema
from marvin.services.content_validator import ContentValidationError, validate_entry_content


def _schema(**extra) -> EntryTypeSchemaDefinition:
    return EntryTypeSchemaDefinition.model_validate({"fields": [{"key": "width", "label": "Width", "type": "number", **extra}]})


def test_a_number_has_no_unit_unless_it_names_one():
    assert _schema().fields[0].unit is None
    assert _schema(unit="mm").fields[0].unit == "mm"


def test_a_unit_is_tidied_and_an_empty_one_is_no_unit():
    assert _schema(unit="  kg ").fields[0].unit == "kg"
    assert _schema(unit="   ").fields[0].unit is None
    assert _schema(unit="").fields[0].unit is None


def test_a_unit_is_short_text():
    assert _schema(unit="%").fields[0].unit == "%"
    assert _schema(unit="m" * 20).fields[0].unit == "m" * 20
    for bad in ("m" * 21, 5, ["mm"]):
        with pytest.raises(ValueError):
            _schema(unit=bad)


def test_the_value_is_still_a_plain_number_with_its_limits():
    field = _schema(unit="mm", min=0, max=1500)
    validate_entry_content(field, {"width": 1370})
    validate_entry_content(field, {"width": 12.5})
    with pytest.raises(ContentValidationError, match="exceeds maximum"):
        validate_entry_content(field, {"width": 1501})
    with pytest.raises(ContentValidationError, match="Expected number"):
        validate_entry_content(field, {"width": "1370 mm"})


def test_the_ai_is_told_the_unit():
    out = entry_type_to_output_schema(_schema(unit="mm"), "Fabric")["properties"]["width"]
    assert out["type"] == "number"
    assert "in mm" in out["description"]
    plain = entry_type_to_output_schema(_schema(), "Fabric")["properties"]["width"]
    assert plain["type"] == "number"
    assert " in " not in plain["description"]
