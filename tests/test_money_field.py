"""The ``money`` entry-type field: one currency fixed by the field, a plain number in it, no more decimals than the currency has, the limits,
the currency table, the AI schema and a round trip through the API."""

import json
from pathlib import Path

import pytest

from marvin.schemas.platform.entry_type_schema import EntryTypeSchemaDefinition, MoneyFieldSchema
from marvin.services.ai.compose import entry_type_to_output_schema
from marvin.services.content_validator import ContentValidationError, validate_entry_content
from marvin.services.currencies import amount_problem, currency_decimals
from tests import _content_role_gates as gates

P = gates.P
workspace = gates.workspace  # fixture: a workspace with a signed-in user
ROOT = Path(__file__).resolve().parent.parent


def _schema(**extra) -> EntryTypeSchemaDefinition:
    return EntryTypeSchemaDefinition.model_validate({"fields": [{"key": "price", "label": "Price", "type": "money", **extra}]})


def test_a_money_field_is_part_of_the_schema_and_defaults_to_dollars():
    field = _schema().fields[0]
    assert isinstance(field, MoneyFieldSchema)
    assert field.currency == "USD"


@pytest.mark.parametrize("value", [0, 1, 12, 12.5, 12.34, 0.01, -3.5, 1234567.89, 0.0])
def test_a_plain_number_with_up_to_two_decimals_is_an_amount_in_dollars(value):
    validate_entry_content(_schema(), {"price": value})


def test_no_amount_is_not_set_and_is_accepted_unless_required():
    validate_entry_content(_schema(), {"price": None})
    with pytest.raises(ContentValidationError, match="Required field is missing or null"):
        validate_entry_content(_schema(required=True), {"price": None})


@pytest.mark.parametrize("value", [12.345, 0.001, 0.1 + 0.2, 1e-05])
def test_more_decimals_than_the_currency_has_is_refused(value):
    with pytest.raises(ContentValidationError, match="has at most 2 decimals"):
        validate_entry_content(_schema(), {"price": value})


@pytest.mark.parametrize("value", ["12.50", "$12", True, False, [1], {"n": 1}, "", float("nan"), float("inf")])
def test_only_a_plain_finite_number_is_an_amount(value):
    with pytest.raises(ContentValidationError):
        validate_entry_content(_schema(), {"price": value})


def test_the_currency_sets_how_many_decimals_an_amount_may_have():
    yen = _schema(currency="JPY")
    validate_entry_content(yen, {"price": 1500})
    validate_entry_content(yen, {"price": 1500.0})
    with pytest.raises(ContentValidationError, match="no decimals"):
        validate_entry_content(yen, {"price": 1500.5})
    dinar = _schema(currency="KWD")
    validate_entry_content(dinar, {"price": 1.234})
    with pytest.raises(ContentValidationError, match="at most 3 decimals"):
        validate_entry_content(dinar, {"price": 1.2345})


def test_the_limits_are_in_the_fields_currency():
    capped = _schema(min=1, max=100)
    validate_entry_content(capped, {"price": 1})
    validate_entry_content(capped, {"price": 100})
    with pytest.raises(ContentValidationError, match=r"0\.5 USD is less than the minimum 1"):
        validate_entry_content(capped, {"price": 0.5})
    with pytest.raises(ContentValidationError, match=r"100\.01 USD exceeds the maximum 100"):
        validate_entry_content(capped, {"price": 100.01})


def test_a_negative_amount_is_allowed_unless_a_minimum_forbids_it():
    validate_entry_content(_schema(), {"price": -20})
    with pytest.raises(ContentValidationError, match="less than the minimum"):
        validate_entry_content(_schema(min=0), {"price": -20})


def test_the_currency_code_is_tidied_and_must_be_a_known_one():
    assert _schema(currency=" eur ").fields[0].currency == "EUR"
    for bad in ("DOLLAR", "US", "", "XXX", "DEM", 5, None):
        with pytest.raises(ValueError, match="not a currency code"):
            _schema(currency=bad)


def test_the_least_must_not_exceed_the_most_and_the_limits_and_default_must_fit_the_currency():
    with pytest.raises(ValueError, match="most must not be less"):
        _schema(min=10, max=5)
    with pytest.raises(ValueError, match="no decimals"):
        _schema(currency="JPY", max=99.5)
    with pytest.raises(ValueError, match="at most 2 decimals"):
        _schema(defaultValue=1.005)
    assert _schema(currency="JPY", defaultValue=500, min=0, max=100000).fields[0].default_value == 500


def test_the_ai_is_asked_for_a_number_in_the_currency():
    out = entry_type_to_output_schema(_schema(currency="EUR"), "Fabric")["properties"]["price"]
    assert out["type"] == "number"
    assert "in EUR" in out["description"]
    assert "at most 2 decimals" in out["description"]
    yen = entry_type_to_output_schema(_schema(currency="JPY"), "Fabric")["properties"]["price"]
    assert "a whole number" in yen["description"]


# The currency table.


def test_the_known_currencies_have_iso_decimals():
    assert (currency_decimals("USD"), currency_decimals("EUR"), currency_decimals("GBP")) == (2, 2, 2)
    assert (currency_decimals("JPY"), currency_decimals("KRW"), currency_decimals("XAF")) == (0, 0, 0)
    assert (currency_decimals("KWD"), currency_decimals("BHD"), currency_decimals("TND")) == (3, 3, 3)
    # ISO keeps two where CLDR, which counts coins in use, says none.
    assert (currency_decimals("ALL"), currency_decimals("IRR"), currency_decimals("AFN")) == (2, 2, 2)


def test_retired_and_fund_codes_are_not_offered():
    for code in ("DEM", "ADP", "ZWL", "VEF", "HRK", "BYR", "XAU", "XDR", "CLF", "XXX", "usd"):
        assert currency_decimals(code) is None, code


def test_the_front_end_has_the_same_table_as_the_backend():
    backend = (ROOT / "src/marvin/services/currencies.json").read_bytes()
    assert backend == (ROOT / "frontend/src/lib/currencyData.json").read_bytes()
    table = json.loads(backend)["currencies"]
    codes = [c["code"] for c in table]
    assert len(codes) == len(set(codes)) > 100
    assert codes == sorted(codes)
    for item in table:
        assert set(item) == {"code", "name", "symbol", "digits"}
        assert len(item["code"]) == 3 and item["name"] and item["symbol"] and item["digits"] in (0, 2, 3)
        assert _schema(currency=item["code"]).fields[0].currency == item["code"]


def test_amount_problem_says_what_is_wrong():
    assert amount_problem(1.5, "USD") is None
    assert "not a currency" in amount_problem(1, "ZZZ")
    assert "got str" in amount_problem("1", "USD")


# Through the API.


def test_an_entry_type_with_money_saves_and_checks_entries_through_the_api(workspace):
    client = gates._sign_in(workspace, gates.AD)
    made = client.post(
        f"{P}/entry-types",
        json={"name": "Fabric", "schemaJson": {"fields": [{"key": "price", "label": "Price", "type": "money", "currency": "EUR", "min": 0}]}},
    )
    assert made.status_code in (200, 201), made.text
    field = made.json()["schemaJson"]["fields"][0]
    assert (field["type"], field["currency"]) == ("money", "EUR")
    type_id = made.json()["id"]
    ok = client.post(f"{P}/entries", json={"entry_type_id": type_id, "title": "Silk", "data_json": {"price": 18.5}})
    assert ok.status_code in (200, 201), ok.text
    assert ok.json()["dataJson"]["price"] == 18.5
    assert client.post(f"{P}/entries", json={"entry_type_id": type_id, "title": "Odd", "data_json": {"price": 18.555}}).status_code in (400, 422)
    negative = client.post(f"{P}/entries", json={"entry_type_id": type_id, "title": "Neg", "data_json": {"price": -1}})
    assert negative.status_code in (400, 422), negative.text
    assert "minimum" in negative.text
