"""Entry type schema definition models for schema-driven content.

This module defines the field schema models that power Marvin's schema-driven
content system. Entry Types define schemas that specify what fields exist,
how they are edited, and validation rules.

The schema uses discriminated unions (via Pydantic's Literal types) to model
different field types, following Marvin's existing pattern from scheduled tasks
(schedule_type: Literal["cron", "interval", "once"]).
"""

import re
from typing import Annotated, Any, Literal

from pydantic import ConfigDict, Field, StringConstraints, field_validator, model_validator

from marvin.schemas._marvin import _MarvinModel


class BaseFieldSchema(_MarvinModel):
    """Base schema for all field types.

    Defines common properties shared across all field types:
    - Identification (key, label)
    - Validation (required, default_value)
    - UI hints (placeholder, help_text, read_only)
    """

    key: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, pattern=r"^[a-zA-Z_][a-zA-Z0-9_]*$")]
    """Field identifier (used as key in data_json). Must be a valid Python identifier."""

    label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    """Display label shown to editors in the UI."""

    required: bool = Field(default=False)
    """Whether this field is mandatory. Validated when creating/updating entries."""

    default_value: Any | None = Field(default=None, alias="defaultValue")
    """Default value used when field is not provided."""

    placeholder: str | None = None
    """Placeholder text shown in empty inputs."""

    help_text: str | None = Field(default=None, alias="helpText")
    """Help text shown to editors to explain the field's purpose. Also fed to AI compose as
    context, so keep it useful for both a human filling the form and the model authoring the field."""

    ai_hint: str | None = Field(default=None, alias="aiHint")
    """Directive, AI-only authoring guidance for this field (e.g. desired length, voice, what to
    include). Layered on top of help_text in the compose prompt; not shown as form helper text."""

    read_only: bool = Field(default=False, alias="readOnly")
    """If true, field cannot be edited (useful for computed/system fields)."""

    exclusive_with: list[Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[a-zA-Z_][a-zA-Z0-9_]*$")]] | None = Field(
        default=None, alias="exclusive_with"
    )
    """Fields this one takes turns with: one of them may hold something, not both (a script written in the box, or the same
    script as a file). The form shows the other one closed while one is filled, and a write that would fill both is refused.
    Either side naming the other is enough. A name that is not a field of the type is ignored (a package applying it is refused)."""

    @field_validator("exclusive_with")
    @classmethod
    def _exclusive_with_others(cls, value: list[str] | None, info) -> list[str] | None:
        if not value:
            return None
        if len(set(value)) != len(value):
            raise ValueError("exclusive_with names each field once")
        if info.data.get("key") in value:
            raise ValueError("exclusive_with names the other fields, not the field itself")
        return value


class TextFieldSchema(BaseFieldSchema):
    """Single-line text input field."""

    type: Literal["text"]
    min: int | None = Field(default=None, description="Minimum string length")
    max: int | None = Field(default=None, description="Maximum string length")
    pattern: str | None = Field(default=None, description="Regex pattern for validation")


class TextareaFieldSchema(BaseFieldSchema):
    """Multi-line plain text field."""

    type: Literal["textarea"]
    min: int | None = Field(default=None, description="Minimum string length")
    max: int | None = Field(default=None, description="Maximum string length")
    rows: int | None = Field(default=None, description="Number of visible rows")
    format: Literal["fountain"] | None = Field(
        default=None,
        description="What the text is, so the field can show it: `fountain` (a screenplay) adds a Preview tab that draws it as one.",
    )
    display: Literal["report"] | None = Field(
        default=None,
        description="How a read-only field shows its text: `report` (what a job wrote, like a check or a plan) draws it as the guided steps "
        "show a job's result, with the text as written one click away.",
    )


class MarkdownFieldSchema(BaseFieldSchema):
    """Markdown editor field."""

    type: Literal["markdown"]
    format: Literal["fountain"] | None = Field(
        default=None,
        description="What the text is, so the field can show it: `fountain` (a screenplay) makes the Preview tab draw it as one, and leaves out the "
        "media embed button.",
    )
    auto_embed: bool = Field(default=True, alias="autoEmbed")
    """A supported media link (YouTube, Vimeo, Spotify, …) alone on its own line becomes a player on the
    site (published under the entry's ``embeds``). ``false`` keeps every link in this field a plain link."""


class NumberFieldSchema(BaseFieldSchema):
    """Numeric input field (integer or float)."""

    type: Literal["number"]
    min: float | None = None
    max: float | None = None
    step: float | None = Field(default=None, description="Increment step for number input")
    unit: str | None = Field(
        default=None,
        max_length=20,
        description="A unit shown after the number (mm, kg, %, dB). Display only: the value is still a plain number, in that unit.",
    )
    slider: bool | None = Field(
        default=None,
        description="A drag slider beside the number box (a level from 0 to 1, a length of time). By default (left out) any field with both "
        "`min` and `max` gets one; false opts out; true asks for one where it would not come by itself (a read-only field) and needs `min` "
        "and `max`. The box and its up and down arrows stay: type a value, step it or drag; an empty box means not set.",
    )

    meter: bool = Field(
        default=False,
        description="Also draw a meter bar above the box for a measured value (a level in dB): how far it is from `min` to `max`. "
        "Needs `min` and `max`.",
    )

    @field_validator("unit", mode="before")
    @classmethod
    def _a_unit_is_tidy_text(cls, value: Any) -> Any:
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value

    @model_validator(mode="after")
    def _a_slider_or_meter_needs_its_ends(self):
        if (self.slider is True or self.meter) and (self.min is None or self.max is None or self.max <= self.min):
            raise ValueError("a slider or a meter needs a min and a max above it")
        return self


class BooleanFieldSchema(BaseFieldSchema):
    """Boolean toggle/checkbox field."""

    type: Literal["boolean"]


class SelectFieldSchema(BaseFieldSchema):
    """Dropdown selection field with predefined options."""

    type: Literal["select"]
    options: list[str] = Field(..., description="Valid options for selection", min_length=1)
    multiple: bool = Field(default=False, description="Allow multiple selections")


class DateFieldSchema(BaseFieldSchema):
    """Date picker field (date only, no time)."""

    type: Literal["date"]


class DateTimeFieldSchema(BaseFieldSchema):
    """Date and time picker field."""

    type: Literal["datetime"]


COLOR_PATTERN = r"^#[0-9a-fA-F]{6}\Z"
"""A color value: `#rrggbb`, six hex digits, upper or lower case, and nothing after them (the pattern ends with an end-of-text anchor,
not `$`, which also matches before a trailing newline)."""


class ColorFieldSchema(BaseFieldSchema):
    """Color picker field. The value is a color as `#rrggbb` (empty = not set), the same text a stylesheet or a
    site's code can use as it is."""

    type: Literal["color"]

    @field_validator("default_value")
    @classmethod
    def _default_is_a_color(cls, value: Any) -> Any:
        if value is None or value == "":
            return value
        if not isinstance(value, str) or not re.match(COLOR_PATTERN, value):
            raise ValueError("A color's default must be #rrggbb (six hex digits), for example #1f6feb")
        return value


class EmojiFieldSchema(BaseFieldSchema):
    """Emoji field. The value is one emoji such as 🧵 (empty = not set), picked from a grid or pasted from the keyboard's own picker."""

    type: Literal["emoji"]

    @field_validator("default_value")
    @classmethod
    def _default_is_an_emoji(cls, value: Any) -> Any:
        from marvin.services.emoji_text import is_one_emoji

        if value is None or value == "":
            return value
        if not isinstance(value, str) or not is_one_emoji(value):
            raise ValueError("An emoji's default must be one emoji, for example 🧵")
        return value


class UrlFieldSchema(BaseFieldSchema):
    """Link field. The value is a web address (`https://…`, or `http://…`) or a path on the site (`/about`); empty = not set."""

    type: Literal["url"]

    @field_validator("default_value")
    @classmethod
    def _default_is_a_link(cls, value: Any) -> Any:
        from marvin.services.link_text import link_problem

        if value is None or value == "":
            return value
        if not isinstance(value, str) or link_problem(value):
            raise ValueError("A link's default must be a web address (https://…) or a path starting with /")
        return value


class EmailFieldSchema(BaseFieldSchema):
    """Email address field. The value is an address such as name@example.com (empty = not set)."""

    type: Literal["email"]

    @field_validator("default_value")
    @classmethod
    def _default_is_an_email(cls, value: Any) -> Any:
        from marvin.services.link_text import email_problem

        if value is None or value == "":
            return value
        if not isinstance(value, str) or email_problem(value):
            raise ValueError("An email field's default must be an address such as name@example.com")
        return value


class TextListFieldSchema(BaseFieldSchema):
    """A list of short texts: tags, keywords, ingredients. The value is a list of strings; no list (null) means not set."""

    type: Literal["text-list"]
    min: int | None = Field(default=None, ge=0, description="The fewest items a list may hold")
    max: int | None = Field(default=None, ge=1, description="The most items a list may hold")
    max_length: int = Field(default=100, ge=1, le=1000, description="The longest an item may be, in characters")
    unique: bool = Field(default=True, description="Refuse the same item twice (capitals do not make an item different)")

    @model_validator(mode="after")
    def _the_ends_make_sense(self):
        if self.min is not None and self.max is not None and self.max < self.min:
            raise ValueError("a list's most items must not be fewer than its fewest")
        return self

    @field_validator("default_value")
    @classmethod
    def _default_is_a_list_of_texts(cls, value: Any) -> Any:
        if value is None:
            return value
        if not isinstance(value, list) or not all(isinstance(item, str) and item.strip() for item in value):
            raise ValueError("A text list's default must be a list of non-empty texts")
        return value


class ColorListFieldSchema(BaseFieldSchema):
    """A palette: a list of colors, each `#rrggbb`. The value is a list of strings; no list (null) means not set."""

    type: Literal["color-list"]
    min: int | None = Field(default=None, ge=0, description="The fewest colors a palette may hold")
    max: int | None = Field(default=None, ge=1, description="The most colors a palette may hold")
    unique: bool = Field(default=True, description="Refuse the same color twice (capitals do not make a color different)")

    @model_validator(mode="after")
    def _the_ends_make_sense(self):
        if self.min is not None and self.max is not None and self.max < self.min:
            raise ValueError("a palette's most colors must not be fewer than its fewest")
        return self

    @field_validator("default_value")
    @classmethod
    def _default_is_a_list_of_colors(cls, value: Any) -> Any:
        if value is None:
            return value
        if not isinstance(value, list) or not all(isinstance(item, str) and re.match(COLOR_PATTERN, item) for item in value):
            raise ValueError("A palette's default must be a list of colors, each #rrggbb")
        return value


class LocationFieldSchema(BaseFieldSchema):
    """A place as map coordinates: `{"lat": 40.7128, "lng": -74.006}`, with an optional one-line `name` for it. Latitude is -90 to 90 and
    longitude -180 to 180, in degrees. Nothing here looks a place up: the coordinates are typed, or taken from the device when the person asks
    ("Use my location"); null = not set."""

    type: Literal["location"]

    @field_validator("default_value")
    @classmethod
    def _default_is_a_place(cls, value: Any) -> Any:
        if value is None:
            return value
        from marvin.services.places import place_problem

        if problem := place_problem(value):
            raise ValueError(f"A location's default is not a place: {problem}")
        return value


class PersonFieldSchema(BaseFieldSchema):
    """A person: one member of this workspace, picked from a list of the workspace's members. The value is the member's user id (a UUID as text);
    null = nobody. The server checks that a person who is newly chosen is a member; one who has since left the workspace stays in the entry until
    someone changes it. Offering the list takes `GET /api/platform/people` (names only)."""

    type: Literal["person"]

    @field_validator("default_value")
    @classmethod
    def _default_is_a_user_id(cls, value: Any) -> Any:
        if value is None:
            return value
        from marvin.services.people import person_problem

        if problem := person_problem(value):
            raise ValueError(f"A person field's default: {problem}")
        return value


class DurationFieldSchema(BaseFieldSchema):
    """A length of time. The value is a number of seconds (90 for a minute and a half, 1.5 for a second and a half); null = not set."""

    type: Literal["duration"]
    min: float | None = Field(default=None, ge=0, description="The shortest it may be, in seconds")
    max: float | None = Field(default=None, gt=0, description="The longest it may be, in seconds")

    @model_validator(mode="after")
    def _the_ends_make_sense(self):
        if self.min is not None and self.max is not None and self.max < self.min:
            raise ValueError("a duration's longest must not be shorter than its shortest")
        return self

    @field_validator("default_value")
    @classmethod
    def _default_is_a_number_of_seconds(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, bool) or not isinstance(value, int | float) or value < 0 or value != value or value in (float("inf"), float("-inf")):
            raise ValueError("A duration's default must be a number of seconds, 0 or more")
        return value


class MoneyFieldSchema(BaseFieldSchema):
    """An amount of money in one currency, fixed by the field (`currency`, an ISO 4217 code such as USD). The value is a plain number in that
    currency's main unit (12.5 is twelve dollars fifty), with no more decimals than the currency has; null = not set. It sorts and filters
    as a number."""

    type: Literal["money"]
    currency: str = Field(default="USD", description="The currency, as its ISO 4217 code: USD, EUR, JPY, ...")
    min: float | None = Field(default=None, description="The least it may be, in the field's currency")
    max: float | None = Field(default=None, description="The most it may be, in the field's currency")

    @field_validator("currency", mode="before")
    @classmethod
    def _a_known_currency(cls, value: Any) -> Any:
        from marvin.services.currencies import currency_decimals

        code = value.strip().upper() if isinstance(value, str) else value
        if not isinstance(code, str) or currency_decimals(code) is None:
            raise ValueError(f"{value!r} is not a currency code this server knows (use an ISO 4217 code such as USD, EUR or JPY)")
        return code

    @model_validator(mode="after")
    def _the_limits_and_default_make_sense(self):
        from marvin.services.currencies import amount_problem

        if self.min is not None and self.max is not None and self.max < self.min:
            raise ValueError("a money field's most must not be less than its least")
        for limit in (self.min, self.max, self.default_value):
            if limit is not None and (problem := amount_problem(limit, self.currency)):
                raise ValueError(problem)
        return self


class RatingFieldSchema(BaseFieldSchema):
    """A rating from 1 to `max` stars (5 by default). The value is a whole number; null = not rated."""

    type: Literal["rating"]
    max: int = Field(default=5, ge=2, le=10, description="How many stars: a rating runs from 1 to this")

    @model_validator(mode="after")
    def _the_default_is_a_rating(self):
        value = self.default_value
        if value is not None and (isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= self.max):
            raise ValueError(f"A rating's default must be a whole number from 1 to {self.max}")
        return self


class JsonFieldSchema(BaseFieldSchema):
    """Free-form JSON object field.

    Allows arbitrary JSON data (object, array, etc).
    Use sparingly - prefer structured fields when possible.
    """

    type: Literal["json"]


class EmbedFieldSchema(BaseFieldSchema):
    """A media player slot. Value is a supported media link (YouTube, Vimeo, Spotify, SoundCloud, …),
    published resolved under the entry's ``embeds``."""

    type: Literal["embed"]
    providers: list[str] | None = Field(default=None, description="Allowed provider keys (e.g. ['youtube', 'vimeo']); empty = any")

    @field_validator("providers")
    @classmethod
    def _known_providers(cls, value: list[str] | None) -> list[str] | None:
        if not value:
            return None
        from marvin.services.media_embeds.providers import PROVIDERS

        unknown = [p for p in value if p not in PROVIDERS]
        if unknown:
            raise ValueError(f"Unknown media providers {unknown}; known: {sorted(PROVIDERS)}")
        return value


class AssetFieldSchema(BaseFieldSchema):
    """A single linked asset (image/file). Value is an asset id."""

    type: Literal["asset"]
    role: str | None = None
    """The role the attachment gets (``hero``, ``gallery``): what the site renderer and the completeness contract look for.
    Defaults to the field's key."""
    preview: Literal["text"] | None = None
    """``text``: the chosen file is text (a script, whatever its file type says) and the form can show it, read-only, under the field."""
    model_config = ConfigDict(extra="allow")


class AssetListFieldSchema(BaseFieldSchema):
    """Multiple linked assets. Value is a list of asset ids."""

    type: Literal["asset-list"]
    min: int | None = None
    max: int | None = None
    role: str | None = None
    """The role the attachment gets (``hero``, ``gallery``): what the site renderer and the completeness contract look for.
    Defaults to the field's key."""
    model_config = ConfigDict(extra="allow")


class ResourceFieldSchema(BaseFieldSchema):
    """A single linked resource. Value is a resource id."""

    type: Literal["resource"]
    role: str | None = None
    """The role the attachment gets (``hero``, ``gallery``): what the site renderer and the completeness contract look for.
    Defaults to the field's key."""
    model_config = ConfigDict(extra="allow")


class ResourceListFieldSchema(BaseFieldSchema):
    """Multiple linked resources. Value is a list of resource ids."""

    type: Literal["resource-list"]
    min: int | None = None
    max: int | None = None
    role: str | None = None
    """The role the attachment gets (``hero``, ``gallery``): what the site renderer and the completeness contract look for.
    Defaults to the field's key."""
    model_config = ConfigDict(extra="allow")


# What a table's columns may be: the simple kinds a cell can hold, with each kind's own settings (a currency, the options of a choice, a
# number's limits). No lists, people, pictures or tables inside a table.
TableColumnSchema = Annotated[
    TextFieldSchema
    | NumberFieldSchema
    | MoneyFieldSchema
    | BooleanFieldSchema
    | SelectFieldSchema
    | DateFieldSchema
    | ColorFieldSchema
    | UrlFieldSchema,
    Field(discriminator="type"),
]

MAX_TABLE_COLUMNS = 20
MAX_TABLE_ROWS = 1000


class TableFieldSchema(BaseFieldSchema):
    """A table: an ordered list of rows, each row an object with one cell for each of the `columns` (`{"date": "2026-12-30", "note": "cut for a vest",
    "mm": -450}`). A column is a field of a simple kind (text, number, money, boolean, select, date, color, link) with that kind's settings; an empty
    cell is left out of the row. The value is the list of rows; no rows (null) means not set. At most `max_rows` rows (200 unless set)."""

    type: Literal["table"]
    columns: list[TableColumnSchema] = Field(..., min_length=1, max_length=MAX_TABLE_COLUMNS, description="The table's columns, left to right")
    min_rows: int | None = Field(default=None, ge=0, le=MAX_TABLE_ROWS, description="The fewest rows a table may hold")
    max_rows: int = Field(default=200, ge=1, le=MAX_TABLE_ROWS, description="The most rows a table may hold")

    @model_validator(mode="after")
    def _the_columns_and_rows_make_sense(self):
        seen: set[str] = set()
        for column in self.columns:
            if column.key in seen:
                raise ValueError(f"two columns are called '{column.key}'")
            seen.add(column.key)
            if column.read_only:
                raise ValueError(f"the column '{column.key}' cannot be read-only: a table has no cell the editor cannot change")
            if column.default_value is not None:
                raise ValueError(f"the column '{column.key}' cannot have a default: a new row starts empty")
            if getattr(column, "multiple", False):
                raise ValueError(f"the column '{column.key}' takes one choice: a cell holds one value")
        if self.min_rows is not None and self.min_rows > self.max_rows:
            raise ValueError("a table's fewest rows must not be more than its most")
        return self

    @field_validator("default_value")
    @classmethod
    def _no_default_table(cls, value: Any) -> Any:
        if value is not None:
            raise ValueError("A table has no default: it starts with no rows")
        return value

    def column(self, key: str) -> "TableColumnSchema | None":
        return next((column for column in self.columns if column.key == key), None)


# Discriminated union of all field types. Asset/resource relationship fields are first-class
# here (they also render via the entry editor's sidebar pickers).
FieldSchema = Annotated[
    TextFieldSchema
    | TextareaFieldSchema
    | MarkdownFieldSchema
    | NumberFieldSchema
    | BooleanFieldSchema
    | SelectFieldSchema
    | DateFieldSchema
    | DateTimeFieldSchema
    | ColorFieldSchema
    | EmojiFieldSchema
    | UrlFieldSchema
    | EmailFieldSchema
    | TextListFieldSchema
    | ColorListFieldSchema
    | DurationFieldSchema
    | RatingFieldSchema
    | TableFieldSchema
    | LocationFieldSchema
    | PersonFieldSchema
    | MoneyFieldSchema
    | JsonFieldSchema
    | EmbedFieldSchema
    | AssetFieldSchema
    | AssetListFieldSchema
    | ResourceFieldSchema
    | ResourceListFieldSchema,
    Field(discriminator="type"),
]
"""
Discriminated union of all field schema types.

Pydantic automatically validates and deserializes to the correct field type
based on the 'type' field.

Note: Asset and Resource relationships are managed through the entry edit UI
sidebar, not through the schema system.
"""


class EntryTypeSchemaDefinition(_MarvinModel):
    """Entry type schema definition.

    Defines the structure of an Entry Type's content model:
    - What fields exist
    - Field types and validation rules
    - Default values
    - UI configuration

    This schema is stored in entry_types.schema_json and used to validate
    entries.data_json when creating/updating entries.

    Example:
        ```json
        {
            "fields": [
                {
                    "key": "body",
                    "label": "Content",
                    "type": "markdown",
                    "required": false
                },
                {
                    "key": "difficulty",
                    "label": "Difficulty",
                    "type": "select",
                    "options": ["beginner", "intermediate", "advanced"],
                    "defaultValue": "beginner"
                }
            ]
        }
        ```
    """

    fields: list[FieldSchema] = Field(default_factory=list)
    """List of field definitions for this entry type."""

    def exclusive_pairs(self) -> list[tuple[FieldSchema, FieldSchema]]:
        """The pairs of fields that take turns (``exclusive_with``, from either side), each once, in schema order. A name that is
        not a field here is left out."""
        pairs: list[tuple[FieldSchema, FieldSchema]] = []
        seen: set[frozenset[str]] = set()
        for field in self.fields:
            for other_key in field.exclusive_with or []:
                other = self.get_field(other_key)
                pair = frozenset((field.key, other_key))
                if other is None or other is field or pair in seen:
                    continue
                seen.add(pair)
                pairs.append((field, other))
        return pairs

    def get_field(self, key: str) -> FieldSchema | None:
        """Get a field definition by key.

        Args:
            key: The field key to search for

        Returns:
            The field schema if found, None otherwise
        """
        for field in self.fields:
            if field.key == key:
                return field
        return None

    def get_required_fields(self) -> list[FieldSchema]:
        """Get all required fields.

        Returns:
            List of field schemas marked as required
        """
        return [field for field in self.fields if field.required]

    def get_field_keys(self) -> set[str]:
        """Get all field keys defined in the schema.

        Returns:
            Set of field keys
        """
        return {field.key for field in self.fields}
