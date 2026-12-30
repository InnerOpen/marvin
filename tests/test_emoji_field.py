"""The ``emoji`` entry-type field: what counts as one emoji, the schema, the value check, the AI schema map and a round trip through the API."""

import pytest

from marvin.schemas.platform.entry_type_schema import EmojiFieldSchema, EntryTypeSchemaDefinition
from marvin.services.ai.compose import entry_type_to_output_schema
from marvin.services.content_validator import ContentValidationError, validate_entry_content
from marvin.services.emoji_text import emoji_count, is_one_emoji
from tests import _content_role_gates as gates

P = gates.P
workspace = gates.workspace  # fixture: a workspace with a signed-in user

# Built from code points so the file shows exactly what is tested.
THREAD = "\U0001f9f5"  # 🧵
STAR = "⭐"  # ⭐
HEART = "❤️"  # ❤️ (a heart and the variation selector)
THUMBS_MEDIUM = "\U0001f44d\U0001f3fd"  # 👍🏽 (a skin tone)
FAMILY = "\U0001f468‍\U0001f469‍\U0001f467‍\U0001f466"  # 👨‍👩‍👧‍👦 (joined)
FLAG_GB = "\U0001f1ec\U0001f1e7"  # 🇬🇧 (two regional indicators)
FLAG_ENGLAND = "\U0001f3f4" + "".join(chr(0xE0000 + ord(c)) for c in "gbeng") + "\U000e007f"  # 🏴 and tag characters
KEYCAP_ONE = "1️⃣"  # 1️⃣
COPYRIGHT = "©️"  # ©️
ONE = [THREAD, STAR, HEART, THUMBS_MEDIUM, FAMILY, FLAG_GB, FLAG_ENGLAND, KEYCAP_ONE, COPYRIGHT, "✅", "\U0001f600", "☀"]


def _schema(**extra) -> EntryTypeSchemaDefinition:
    return EntryTypeSchemaDefinition.model_validate({"fields": [{"key": "mark", "label": "Mark", "type": "emoji", **extra}]})


@pytest.mark.parametrize("text", ONE)
def test_one_emoji_of_every_kind_is_one(text):
    assert emoji_count(text) == 1
    assert is_one_emoji(text)


def test_several_emoji_are_counted():
    assert emoji_count(THREAD + STAR) == 2
    assert emoji_count(FLAG_GB + FLAG_GB) == 2
    assert not is_one_emoji(THREAD + STAR)


@pytest.mark.parametrize(
    "text", ["", "a", "smile", "1", "#", "12", "é", "中", " ", THREAD + " ", " " + THREAD, THREAD + "a", "\U0001f1ec", "‍", "️", "⃣"]
)
def test_anything_that_is_not_exactly_one_emoji_is_refused(text):
    assert not is_one_emoji(text)


def test_a_very_long_run_is_refused_even_if_every_part_is_an_emoji():
    assert not is_one_emoji("\U0001f468" + "‍\U0001f469" * 20)


def test_an_emoji_field_is_part_of_the_schema():
    field = _schema().fields[0]
    assert isinstance(field, EmojiFieldSchema)
    assert (field.type, field.key, field.required) == ("emoji", "mark", False)


@pytest.mark.parametrize("value", ONE)
def test_one_emoji_is_accepted(value):
    validate_entry_content(_schema(), {"mark": value})


@pytest.mark.parametrize("value", ["", "   ", None])
def test_no_emoji_is_not_set_and_is_accepted_unless_required(value):
    validate_entry_content(_schema(), {"mark": value})


def test_a_required_emoji_must_not_be_null():
    with pytest.raises(ContentValidationError, match="Required field is missing or null"):
        validate_entry_content(_schema(required=True), {"mark": None})


@pytest.mark.parametrize("value", ["smile", "a", THREAD + STAR, THREAD + " ", "12"])
def test_anything_but_one_emoji_is_refused_with_an_example_in_the_message(value):
    with pytest.raises(ContentValidationError, match="Not an emoji"):
        validate_entry_content(_schema(), {"mark": value})


@pytest.mark.parametrize("value", [123, True, [THREAD], {"e": THREAD}])
def test_a_value_that_is_not_text_is_refused(value):
    with pytest.raises(ContentValidationError, match="Expected one emoji"):
        validate_entry_content(_schema(), {"mark": value})


def test_a_default_must_be_one_emoji_or_empty():
    assert _schema(defaultValue=THREAD).fields[0].default_value == THREAD
    assert _schema(defaultValue="").fields[0].default_value == ""
    with pytest.raises(ValueError, match="one emoji"):
        _schema(defaultValue="star")


def test_the_ai_is_told_to_give_one_emoji():
    shade = entry_type_to_output_schema(_schema(), "Badge")["properties"]["mark"]
    assert shade["type"] == "string"
    assert "exactly one emoji" in shade["description"]


def test_an_entry_type_with_an_emoji_field_saves_and_checks_entries_through_the_api(workspace):
    client = gates._sign_in(workspace, gates.AD)
    made = client.post(f"{P}/entry-types", json={"name": "Badge", "schemaJson": {"fields": [{"key": "mark", "label": "Mark", "type": "emoji"}]}})
    assert made.status_code in (200, 201), made.text
    assert made.json()["schemaJson"]["fields"][0]["type"] == "emoji"
    type_id = made.json()["id"]
    ok = client.post(f"{P}/entries", json={"entry_type_id": type_id, "title": "Thread", "data_json": {"mark": THREAD}})
    assert ok.status_code in (200, 201), ok.text
    assert ok.json()["dataJson"]["mark"] == THREAD
    bad = client.post(f"{P}/entries", json={"entry_type_id": type_id, "title": "Word", "data_json": {"mark": "thread"}})
    assert bad.status_code in (400, 422), bad.text
    assert "Not an emoji" in bad.text


def test_every_emoji_the_picker_offers_is_accepted_by_the_field():
    """The picker's list (frontend/src/lib/emojiData.json, built by scripts/generate_emoji_data.py) must never offer one the server refuses."""
    import json
    from pathlib import Path

    data = json.loads((Path(__file__).resolve().parent.parent / "frontend" / "src" / "lib" / "emojiData.json").read_text(encoding="utf-8"))
    offered = [glyph for group in data["groups"] for glyph, _label in group["emoji"]]
    assert len(offered) > 1500
    refused = [glyph.encode("unicode_escape").decode() for glyph in offered if not is_one_emoji(glyph)]
    assert refused == []
