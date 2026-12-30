"""
Compose an entry from a brief.

The key idea: an entry type's field schema (schema_json) already describes exactly what a
valid entry looks like — so we reuse it as the LLM's *output schema*. The model is forced to
return precisely the fields the entry type defines; validation is then free (the entries repo
validates data_json against the same schema on create).

Asset/resource relationships live outside schema_json today (attached separately); when the
entry-type capability manifest (capabilities_json) lands, this is where "needs 1 image" etc.
would be read to drive what the composer gathers.
"""

from marvin.schemas.platform.entry_type_schema import EntryTypeSchemaDefinition

# entry-type field type -> JSON-schema fragment the LLM must satisfy.
_TYPE_MAP: dict[str, dict] = {
    "text": {"type": "string"},
    "textarea": {"type": "string"},
    "markdown": {"type": "string"},
    "number": {"type": "number"},
    "boolean": {"type": "boolean"},
    "date": {"type": "string", "description": "ISO 8601 date (YYYY-MM-DD)"},
    "datetime": {"type": "string", "description": "ISO 8601 datetime"},
    "color": {"type": "string"},
    "emoji": {"type": "string"},
    "url": {"type": "string"},
    "email": {"type": "string"},
    "duration": {"type": "number"},
    "embed": {"type": "string"},
}

# Never invent a media link: an embed field takes a link only when the brief supplies one.
_EMBED_GUIDANCE = "a media link (YouTube, Vimeo, Spotify, SoundCloud, Apple Music/Podcasts, …) copied exactly from the brief, or empty"

# A color field takes exactly #rrggbb; anything else is refused when the entry is saved.
_COLOR_GUIDANCE = "a color as #rrggbb (a # and six hex digits, for example #1f6feb), or empty"
_EMOJI_GUIDANCE = "exactly one emoji (for example 🧵) and nothing else, or empty"
_URL_GUIDANCE = (
    "a link: a full web address starting with https://, or a path on the site starting with /, "
    "copied exactly from the brief and never invented, or empty"
)
_EMAIL_GUIDANCE = "an email address such as name@example.com, copied exactly from the brief and never invented, or empty"
_DURATION_GUIDANCE = "a length of time as a number of seconds (90 for a minute and a half), or empty"
_GUIDANCE = {
    "embed": _EMBED_GUIDANCE,
    "color": _COLOR_GUIDANCE,
    "emoji": _EMOJI_GUIDANCE,
    "url": _URL_GUIDANCE,
    "email": _EMAIL_GUIDANCE,
    "duration": _DURATION_GUIDANCE,
}

# Field types the model should not author in v1 (freeform / not content).
# `location` too: a model does not know where a place is and would make coordinates up, as it would a media link (see _EMBED_GUIDANCE); and `person`:
# it does not know the workspace's members' ids and would invent one; and `table`: rows of cells are data to enter, not content to write.
_SKIP_TYPES = {"json", "location", "person", "table"}


def entry_type_to_output_schema(schema_def: EntryTypeSchemaDefinition, type_name: str) -> dict:
    """Turn an entry type's fields into a JSON output schema: title + summary + content fields.

    `title` maps to the entry's title column, `summary` to summary; everything else becomes
    data_json keyed by the field's `key`. read-only and json fields are skipped.
    """
    props: dict = {
        "title": {"type": "string", "description": f"A concise, human title for this {type_name}."},
        "summary": {"type": "string", "description": "A one-sentence summary."},
    }
    required = ["title"]

    for f in schema_def.fields:
        if getattr(f, "read_only", False) or f.type in _SKIP_TYPES:
            continue
        desc = f.label
        if getattr(f, "help_text", None):
            desc = f"{f.label} — {f.help_text}"
        if getattr(f, "ai_hint", None):
            desc = f"{desc} (AI guidance: {f.ai_hint})"

        if f.type == "text-list":
            # Only the plain array shape goes to the model (providers differ on which limits they accept); the limits are said in words.
            frag = {"type": "array", "items": {"type": "string"}}
            limits = [f"each item one short line of at most {f.max_length} characters"]
            if f.max is not None:
                limits.append(f"at most {f.max} items")
            if f.min is not None:
                limits.append(f"at least {f.min}")
            if f.unique:
                limits.append("no repeats")
            desc = f"{desc} — a list of short texts: {', '.join(limits)}"
        elif f.type == "number" and getattr(f, "unit", None):
            frag = {"type": "number"}
            desc = f"{desc} — a number in {f.unit}"
        elif f.type == "money":
            from marvin.services.currencies import currency_decimals

            places = currency_decimals(f.currency)
            frag = {"type": "number"}
            desc = f"{desc} — an amount in {f.currency}, " + ("a whole number" if places == 0 else f"at most {places} decimals")
        elif f.type == "color-list":
            # The plain array only, as for a list of text; the rules are said in words.
            frag = {"type": "array", "items": {"type": "string"}}
            limits = ["each color as #rrggbb (six hex digits, for example #1f6feb)"]
            if f.max is not None:
                limits.append(f"at most {f.max} colors")
            if f.min is not None:
                limits.append(f"at least {f.min}")
            if f.unique:
                limits.append("no repeats")
            desc = f"{desc} — a palette, a list of colors: {', '.join(limits)}"
        elif f.type == "rating":
            frag = {"type": "integer"}
            desc = f"{desc} — a whole number of stars from 1 to {f.max}"
        elif f.type == "select":
            opts = list(getattr(f, "options", []) or [])
            if getattr(f, "multiple", False):
                frag: dict = {"type": "array", "items": {"type": "string", "enum": opts}}
            else:
                frag = {"type": "string", "enum": opts}
        else:
            frag = dict(_TYPE_MAP.get(f.type, {"type": "string"}))
        frag["description"] = f"{desc} — {_GUIDANCE[f.type]}" if f.type in _GUIDANCE else desc

        props[f.key] = frag
        if f.required:
            required.append(f.key)

    return {"type": "object", "properties": props, "required": required}
