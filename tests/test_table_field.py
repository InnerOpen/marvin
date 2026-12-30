"""The ``table`` entry-type field: columns of simple kinds, rows of cells checked by their column, row limits, what a column may not have, the AI
leaving it alone, and a round trip through the API."""

import pytest

from marvin.schemas.platform.entry_type_schema import EntryTypeSchemaDefinition, TableFieldSchema
from marvin.services.ai.compose import entry_type_to_output_schema
from marvin.services.content_validator import ContentValidationError, validate_entry_content
from tests import _content_role_gates as gates

P = gates.P
workspace = gates.workspace  # fixture: a workspace with a signed-in user

LOG = [
    {"key": "date", "label": "Date", "type": "date"},
    {"key": "note", "label": "Note", "type": "text"},
    {"key": "mm", "label": "Change (mm)", "type": "number"},
]


def _schema(columns=None, **extra) -> EntryTypeSchemaDefinition:
    return EntryTypeSchemaDefinition.model_validate(
        {"fields": [{"key": "log", "label": "Log", "type": "table", "columns": LOG if columns is None else columns, **extra}]}
    )


def _check(value, **extra):
    validate_entry_content(_schema(**extra), {"log": value})


# The field.


def test_a_table_is_part_of_the_schema_with_200_rows_at_most_by_default():
    field = _schema().fields[0]
    assert isinstance(field, TableFieldSchema)
    assert field.max_rows == 200
    assert [column.key for column in field.columns] == ["date", "note", "mm"]


@pytest.mark.parametrize("kind", ["text", "number", "boolean", "date", "color", "url"])
def test_the_simple_kinds_are_columns(kind):
    assert _schema([{"key": "c", "label": "C", "type": kind}]).fields[0].columns[0].type == kind


def test_a_choice_and_a_money_column_bring_their_own_settings():
    field = _schema(
        [
            {"key": "use", "label": "Use", "type": "select", "options": ["Self", "Lining"]},
            {"key": "cost", "label": "Cost", "type": "money", "currency": "EUR"},
        ]
    ).fields[0]
    assert field.columns[0].options == ["Self", "Lining"]
    assert field.columns[1].currency == "EUR"


@pytest.mark.parametrize("kind", ["markdown", "textarea", "text-list", "person", "location", "asset", "json", "table", "rating", "email", "swatch"])
def test_other_kinds_are_not_columns(kind):
    with pytest.raises(ValueError):
        _schema([{"key": "c", "label": "C", "type": kind, "columns": LOG}])


def test_a_table_needs_columns_and_not_too_many():
    for bad in ([], [{"key": f"c{i}", "label": "C", "type": "text"} for i in range(21)]):
        with pytest.raises(ValueError):
            _schema(bad)
    assert len(_schema([{"key": f"c{i}", "label": "C", "type": "text"} for i in range(20)]).fields[0].columns) == 20


def test_column_keys_must_differ():
    with pytest.raises(ValueError, match="two columns are called 'a'"):
        _schema([{"key": "a", "label": "A", "type": "text"}, {"key": "a", "label": "Again", "type": "number"}])


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ({"readOnly": True}, "cannot be read-only"),
        ({"defaultValue": "x"}, "cannot have a default"),
        ({"type": "select", "options": ["a"], "multiple": True}, "takes one choice"),
    ],
)
def test_what_a_column_may_not_have_is_refused_not_ignored(extra, message):
    column = {"key": "c", "label": "C", "type": "text", **extra}
    with pytest.raises(ValueError, match=message):
        _schema([column])


def test_the_row_limits_must_make_sense():
    with pytest.raises(ValueError, match="fewest rows must not be more"):
        _schema(minRows=5, maxRows=2)
    for bad in ({"maxRows": 0}, {"maxRows": 1001}, {"minRows": -1}):
        with pytest.raises(ValueError):
            _schema(**bad)


def test_a_table_has_no_default():
    with pytest.raises(ValueError, match="no default"):
        _schema(defaultValue=[])


# The rows.


def test_rows_of_cells_are_accepted():
    _check([{"date": "2026-12-30", "note": "cut for a vest", "mm": -450}, {"date": "2026-12-31"}, {}])


def test_no_rows_is_not_set_and_an_empty_list_is_accepted_unless_required():
    _check(None)
    _check([])
    with pytest.raises(ContentValidationError, match="Required field is missing or null"):
        _check(None, required=True)
    with pytest.raises(ContentValidationError, match="Needs at least 1 row$"):
        _check([], required=True)


@pytest.mark.parametrize("value", ["rows", {"date": "2026-12-30"}, 5, True])
def test_the_value_must_be_a_list(value):
    with pytest.raises(ContentValidationError, match="Expected a list of rows"):
        _check(value)


@pytest.mark.parametrize("row", ["a row", 5, ["2026-12-30"], None])
def test_a_row_must_be_an_object(row):
    with pytest.raises(ContentValidationError, match="Row 2 must be an object"):
        _check([{}, row])


def test_a_cell_is_checked_by_its_column_and_the_message_says_where():
    with pytest.raises(ContentValidationError, match=r"Row 2, 'Change \(mm\)': Expected number, got str"):
        _check([{"mm": 1}, {"mm": "lots"}])
    with pytest.raises(ContentValidationError, match="Row 1, 'Date'"):
        _check([{"date": "yesterday"}])
    cost = [{"key": "cost", "label": "Cost", "type": "money", "currency": "USD"}]
    with pytest.raises(ContentValidationError, match=r"Row 3, 'Cost': An amount in USD has at most 2 decimals"):
        _check([{"cost": 1}, {"cost": 2.5}, {"cost": 1.005}], columns=cost)
    use = [{"key": "use", "label": "Use", "type": "select", "options": ["Self", "Lining"]}]
    _check([{"use": "Self"}], columns=use)
    with pytest.raises(ContentValidationError, match="Row 1, 'Use'"):
        _check([{"use": "Other"}], columns=use)


def test_a_number_columns_limits_apply_in_every_row():
    limited = [{"key": "n", "label": "N", "type": "number", "min": 0, "max": 10}]
    _check([{"n": 0}, {"n": 10}], columns=limited)
    with pytest.raises(ContentValidationError, match="Row 2, 'N': Value 11 exceeds maximum 10"):
        _check([{"n": 1}, {"n": 11}], columns=limited)


def test_a_required_column_needs_its_cell_in_every_row():
    needs = [{"key": "date", "label": "Date", "type": "date", "required": True}, {"key": "note", "label": "Note", "type": "text"}]
    _check([{"date": "2026-12-30"}], columns=needs)
    with pytest.raises(ContentValidationError, match="Row 2, 'Date': this cell is required"):
        _check([{"date": "2026-12-30"}, {"note": "no date"}], columns=needs)
    with pytest.raises(ContentValidationError, match="Row 1, 'Date': this cell is required"):
        _check([{"date": None}], columns=needs)


def test_a_key_that_is_no_longer_a_column_is_left_alone_so_an_entry_is_never_locked():
    _check([{"date": "2026-12-30", "removed_column": "anything", "another": {"x": 1}}])


def test_the_row_limits_are_enforced():
    limited = {"minRows": 2, "maxRows": 3}
    _check([{}, {}], **limited)
    _check([{}, {}, {}], **limited)
    with pytest.raises(ContentValidationError, match="Needs at least 2 rows"):
        _check([{}], **limited)
    with pytest.raises(ContentValidationError, match="Takes at most 3 rows"):
        _check([{}] * 4, **limited)
    with pytest.raises(ContentValidationError, match="Takes at most 200 rows"):
        _check([{}] * 201)
    with pytest.raises(ContentValidationError, match="Takes at most 1 row$"):
        _check([{}, {}], maxRows=1)


def test_the_ai_is_not_asked_to_fill_a_table():
    schema = EntryTypeSchemaDefinition.model_validate(
        {"fields": [{"key": "log", "label": "Log", "type": "table", "columns": LOG}, {"key": "note", "label": "Note", "type": "text"}]}
    )
    props = entry_type_to_output_schema(schema, "Fabric")["properties"]
    assert "log" not in props
    assert "note" in props


# Through the API.


def test_an_entry_type_with_a_table_saves_and_checks_entries_through_the_api(workspace):
    client = gates._sign_in(workspace, gates.AD)
    made = client.post(
        f"{P}/entry-types", json={"name": "Fabric", "schemaJson": {"fields": [{"key": "log", "label": "Log", "type": "table", "columns": LOG}]}}
    )
    assert made.status_code in (200, 201), made.text
    type_id = made.json()["id"]
    rows = [{"date": "2026-12-30", "note": "bought", "mm": 5000}, {"date": "2026-12-31", "mm": -450}]
    ok = client.post(f"{P}/entries", json={"entry_type_id": type_id, "title": "Silk", "data_json": {"log": rows}})
    assert ok.status_code in (200, 201), ok.text
    assert ok.json()["dataJson"]["log"] == rows
    bad = client.post(f"{P}/entries", json={"entry_type_id": type_id, "title": "Bad", "data_json": {"log": [{"mm": "lots"}]}})
    assert bad.status_code in (400, 422), bad.text
    assert "Row 1, 'Change (mm)'" in bad.text


def test_the_save_check_reads_the_columns_too(workspace):
    client = gates._sign_in(workspace, gates.AD)
    cases = {
        "two columns with one key": [{"key": "a", "label": "A", "type": "text"}, {"key": "a", "label": "A2", "type": "text"}],
        "a column that is read-only": [{"key": "a", "label": "A", "type": "text", "readOnly": True}],
        "a column kind a table does not take": [{"key": "a", "label": "A", "type": "markdown"}],
        "no columns": [],
    }
    for name, columns in cases.items():
        refused = client.post(
            f"{P}/entry-types", json={"name": "T", "schemaJson": {"fields": [{"key": "t", "label": "T", "type": "table", "columns": columns}]}}
        )
        assert refused.status_code == 400, (name, refused.text)
        assert "Invalid field settings: Field 't'" in refused.text, (name, refused.text)
    duplicate = client.post(
        f"{P}/entry-types",
        json={"name": "T2", "schemaJson": {"fields": [{"key": "t", "label": "T", "type": "table", "columns": cases["two columns with one key"]}]}},
    )
    assert "two columns are called 'a'" in duplicate.text
