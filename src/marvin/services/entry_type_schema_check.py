"""Plain-words problems with an entry type's field settings, for the message a save is refused with.

The schema is a free-form dict in the API, so nothing stopped a bad currency, a rating with eleven stars or a field type this server does not
know from being saved; the entry type then saved fine and every entry of it failed with "Entry type has invalid schema". `schema_problems` says
what is wrong, field by field, the way a person editing it would want to read it.
"""

from typing import Any

from pydantic import ValidationError

from marvin.schemas.platform.entry_type_schema import EntryTypeSchemaDefinition

MAX_SHOWN = 5


def _plain(message: str) -> str:
    return message.removeprefix("Value error, ")


def _say(item: dict, setting: str) -> str:
    """The message for one problem: a few that people meet often in words of their own, the rest as the schema says them."""
    kind = item["type"]
    if setting == "key" and kind == "string_pattern_mismatch":
        return (
            "a key starts with a letter or an underscore and has only letters, numbers and underscores "
            "(it is made from the label, so rename the label)"
        )
    if kind == "string_too_short" and setting in ("key", "label"):
        return f"a {setting} cannot be empty"
    if kind == "missing":
        return "this is required"
    return _plain(item["msg"])


def schema_problems(schema_json: Any, limit: int | None = MAX_SHOWN) -> list[str]:
    """What is wrong with these field settings, one line each (at most `limit`, then a count of the rest; `None` for all of them); an empty list when
    they are fine."""
    try:
        EntryTypeSchemaDefinition.model_validate(schema_json)
    except ValidationError as error:
        errors = error.errors()
    else:
        return []

    raw_fields = schema_json.get("fields") if isinstance(schema_json, dict) else None
    lines: list[str] = []
    for item in errors:
        location = item["loc"]
        if (
            len(location) >= 2
            and location[0] == "fields"
            and isinstance(location[1], int)
            and isinstance(raw_fields, list)
            and location[1] < len(raw_fields)
        ):
            raw = raw_fields[location[1]] if isinstance(raw_fields[location[1]], dict) else {}
            where = f"Field '{raw['key']}'" if isinstance(raw.get("key"), str) and raw["key"] else f"Field {location[1] + 1}"
            rest = list(location[2:])
            if rest and rest[0] == raw.get("type"):  # the discriminator's own tag is not a setting
                rest = rest[1:]
            if item["type"] == "union_tag_invalid":
                line = f"{where}: '{raw.get('type')}' is not a field type this server knows"
            elif item["type"] == "union_tag_not_found":
                line = f"{where}: it needs a type"
            else:
                setting = ".".join(str(part) for part in rest)
                line = f"{where}: {setting + ': ' if setting else ''}{_say(item, setting)}"
        else:
            setting = ".".join(str(part) for part in location)
            line = f"{setting + ': ' if setting else ''}{_say(item, setting)}"
        if line not in lines:
            lines.append(line)
    if limit is not None and len(lines) > limit:
        lines = [*lines[:limit], f"and {len(lines) - limit} more"]
    return lines
