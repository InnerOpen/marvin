"""Content validation service for schema-driven entries.

This service validates entry content (data_json) against entry type schemas (schema_json).
It ensures that:
- Required fields are present
- Field values match expected types
- Validation constraints are met (min/max, patterns, options, etc.)
"""

import re
from datetime import datetime
from typing import Any

from marvin.schemas.platform.entry_type_schema import (
    COLOR_PATTERN,
    AssetFieldSchema,
    AssetListFieldSchema,
    BooleanFieldSchema,
    ColorFieldSchema,
    ColorListFieldSchema,
    DateFieldSchema,
    DateTimeFieldSchema,
    DurationFieldSchema,
    EmailFieldSchema,
    EmbedFieldSchema,
    EmojiFieldSchema,
    EntryTypeSchemaDefinition,
    FieldSchema,
    JsonFieldSchema,
    LocationFieldSchema,
    MarkdownFieldSchema,
    MoneyFieldSchema,
    NumberFieldSchema,
    PersonFieldSchema,
    RatingFieldSchema,
    ResourceFieldSchema,
    ResourceListFieldSchema,
    SelectFieldSchema,
    TableFieldSchema,
    TextareaFieldSchema,
    TextFieldSchema,
    TextListFieldSchema,
    UrlFieldSchema,
)
from marvin.services import BaseService


class ContentValidationError(ValueError):
    """Raised when entry content fails schema validation."""

    def __init__(self, field_key: str, message: str):
        """Initialize validation error.

        Args:
            field_key: The field that failed validation
            message: Description of the validation failure
        """
        self.field_key = field_key
        self.message = message
        super().__init__(f"Field '{field_key}': {message}")


class ContentValidator(BaseService):
    """Service for validating entry content against entry type schemas."""

    def _validate_string_constraints(
        self,
        field_key: str,
        value: Any,
        min_length: int | None = None,
        max_length: int | None = None,
        pattern: str | None = None,
    ) -> None:
        """Validate string type and length/pattern constraints.

        Args:
            field_key: The field name for error messages
            value: The value to validate
            min_length: Minimum string length (optional)
            max_length: Maximum string length (optional)
            pattern: Regex pattern to match (optional)

        Raises:
            ContentValidationError: If validation fails
        """
        if not isinstance(value, str):
            raise ContentValidationError(
                field_key,
                f"Expected string, got {type(value).__name__}",
            )

        # Check length constraints
        if min_length is not None and len(value) < min_length:
            raise ContentValidationError(
                field_key,
                f"String length {len(value)} is less than minimum {min_length}",
            )

        if max_length is not None and len(value) > max_length:
            raise ContentValidationError(
                field_key,
                f"String length {len(value)} exceeds maximum {max_length}",
            )

        # Check pattern
        if pattern is not None:
            try:
                if not re.match(pattern, value):
                    raise ContentValidationError(
                        field_key,
                        f"Value does not match pattern: {pattern}",
                    )
            except re.error as e:
                raise ContentValidationError(
                    field_key,
                    f"Invalid regex pattern in schema: {e}",
                ) from e

    def validate_content(
        self,
        schema_definition: EntryTypeSchemaDefinition,
        data_json: dict[str, Any],
    ) -> None:
        """Validate entry content against schema definition.

        Args:
            schema_definition: The entry type's schema definition
            data_json: The entry's content data to validate

        Raises:
            ContentValidationError: If validation fails
        """
        # Check for required fields
        for field in schema_definition.get_required_fields():
            if field.key not in data_json or data_json[field.key] is None:
                raise ContentValidationError(
                    field.key,
                    "Required field is missing or null",
                )

        # Validate each field present in data_json
        for field_key, field_value in data_json.items():
            field_schema = schema_definition.get_field(field_key)

            # Unknown fields are allowed (for flexibility)
            # They'll be stored but won't be validated against schema
            if field_schema is None:
                self.logger.debug(f"Field '{field_key}' not in schema, allowing as custom field")
                continue

            # Skip validation for null values (unless field is required, checked above)
            if field_value is None:
                continue

            # Validate based on field type
            self.validate_field(field_schema, field_value)

    def validate_field(self, field_schema: FieldSchema, value: Any) -> None:
        """Validate a single field value against its schema.

        Args:
            field_schema: The field's schema definition
            value: The field value to validate

        Raises:
            ContentValidationError: If validation fails
        """
        field_key = field_schema.key

        # Dispatch to type-specific validator
        if isinstance(field_schema, TextFieldSchema | TextareaFieldSchema):
            self._validate_text_field(field_schema, value)
        elif isinstance(field_schema, MarkdownFieldSchema):
            self._validate_markdown_field(field_schema, value)
        elif isinstance(field_schema, NumberFieldSchema):
            self._validate_number_field(field_schema, value)
        elif isinstance(field_schema, BooleanFieldSchema):
            self._validate_boolean_field(field_schema, value)
        elif isinstance(field_schema, SelectFieldSchema):
            self._validate_select_field(field_schema, value)
        elif isinstance(field_schema, DateFieldSchema):
            self._validate_date_field(field_schema, value)
        elif isinstance(field_schema, DateTimeFieldSchema):
            self._validate_datetime_field(field_schema, value)
        elif isinstance(field_schema, ColorFieldSchema):
            self._validate_color_field(field_schema, value)
        elif isinstance(field_schema, EmojiFieldSchema):
            self._validate_emoji_field(field_schema, value)
        elif isinstance(field_schema, UrlFieldSchema):
            self._validate_url_field(field_schema, value)
        elif isinstance(field_schema, EmailFieldSchema):
            self._validate_email_field(field_schema, value)
        elif isinstance(field_schema, TextListFieldSchema):
            self._validate_text_list_field(field_schema, value)
        elif isinstance(field_schema, DurationFieldSchema):
            self._validate_duration_field(field_schema, value)
        elif isinstance(field_schema, RatingFieldSchema):
            self._validate_rating_field(field_schema, value)
        elif isinstance(field_schema, TableFieldSchema):
            self._validate_table_field(field_schema, value)
        elif isinstance(field_schema, LocationFieldSchema):
            self._validate_location_field(field_schema, value)
        elif isinstance(field_schema, PersonFieldSchema):
            self._validate_person_field(field_schema, value)
        elif isinstance(field_schema, MoneyFieldSchema):
            self._validate_money_field(field_schema, value)
        elif isinstance(field_schema, ColorListFieldSchema):
            self._validate_color_list_field(field_schema, value)
        elif isinstance(field_schema, JsonFieldSchema):
            self._validate_json_field(field_schema, value)
        elif isinstance(field_schema, EmbedFieldSchema):
            self._validate_embed_field(field_schema, value)
        elif isinstance(field_schema, AssetFieldSchema | ResourceFieldSchema):
            self._validate_reference_field(field_schema, value, is_list=False)
        elif isinstance(field_schema, AssetListFieldSchema | ResourceListFieldSchema):
            self._validate_reference_field(field_schema, value, is_list=True)
        else:
            # Unknown field type - should not happen with discriminated union
            self.logger.warning(f"Unknown field type for field '{field_key}': {type(field_schema)}")

    def _validate_reference_field(self, field_schema: FieldSchema, value: Any, is_list: bool) -> None:
        """Asset/resource reference: an id string, or a list of id strings for list variants."""
        if is_list:
            if not isinstance(value, list):
                raise ContentValidationError(field_schema.key, f"Expected a list of ids, got {type(value).__name__}")
            for item in value:
                if not isinstance(item, str):
                    raise ContentValidationError(field_schema.key, "Each item must be an id string")
        elif not isinstance(value, str):
            raise ContentValidationError(field_schema.key, f"Expected an id string, got {type(value).__name__}")

    def _validate_text_field(self, field_schema: TextFieldSchema | TextareaFieldSchema, value: Any) -> None:
        """Validate text or textarea field."""
        self._validate_string_constraints(
            field_key=field_schema.key,
            value=value,
            min_length=field_schema.min,
            max_length=field_schema.max,
            pattern=getattr(field_schema, "pattern", None),
        )

    def _validate_markdown_field(self, field_schema: MarkdownFieldSchema, value: Any) -> None:
        """Validate markdown field (string type)."""
        if not isinstance(value, str):
            raise ContentValidationError(
                field_schema.key,
                f"Expected string, got {type(value).__name__}",
            )

    def _validate_embed_field(self, field_schema: EmbedFieldSchema, value: Any) -> None:
        """Embed field: a supported media link (empty = unset), from an allowed provider when the field limits them."""
        from marvin.services.media_embeds.matcher import match_url
        from marvin.services.media_embeds.providers import PROVIDERS

        if not isinstance(value, str):
            raise ContentValidationError(field_schema.key, f"Expected a media link, got {type(value).__name__}")
        if not value.strip():
            return
        match = match_url(value)
        if match is None:
            names = ", ".join(p.name for p in PROVIDERS.values())
            raise ContentValidationError(field_schema.key, f"Not a supported media link. Supported: {names}.")
        if field_schema.providers and match.provider.key not in field_schema.providers:
            allowed = ", ".join(PROVIDERS[k].name for k in field_schema.providers if k in PROVIDERS)
            raise ContentValidationError(field_schema.key, f"{match.provider.name} links aren't allowed here (allowed: {allowed}).")

    def _validate_number_field(self, field_schema: NumberFieldSchema, value: Any) -> None:
        """Validate number field."""
        if not isinstance(value, int | float):
            raise ContentValidationError(
                field_schema.key,
                f"Expected number, got {type(value).__name__}",
            )

        # Check range constraints
        if field_schema.min is not None and value < field_schema.min:
            raise ContentValidationError(
                field_schema.key,
                f"Value {value} is less than minimum {field_schema.min}",
            )

        if field_schema.max is not None and value > field_schema.max:
            raise ContentValidationError(
                field_schema.key,
                f"Value {value} exceeds maximum {field_schema.max}",
            )

    def _validate_boolean_field(self, field_schema: BooleanFieldSchema, value: Any) -> None:
        """Validate boolean field."""
        if not isinstance(value, bool):
            raise ContentValidationError(
                field_schema.key,
                f"Expected boolean, got {type(value).__name__}",
            )

    def _validate_select_field(self, field_schema: SelectFieldSchema, value: Any) -> None:
        """Validate select field."""
        if field_schema.multiple:
            # Multiple selection - expect list
            if not isinstance(value, list):
                raise ContentValidationError(
                    field_schema.key,
                    f"Expected list for multiple select, got {type(value).__name__}",
                )

            # Check each value is a valid option
            for item in value:
                if not isinstance(item, str):
                    raise ContentValidationError(
                        field_schema.key,
                        f"Expected string in list, got {type(item).__name__}",
                    )
                if item not in field_schema.options:
                    raise ContentValidationError(
                        field_schema.key,
                        f"Value '{item}' is not a valid option. Valid options: {field_schema.options}",
                    )
        else:
            # Single selection - expect string
            if not isinstance(value, str):
                raise ContentValidationError(
                    field_schema.key,
                    f"Expected string, got {type(value).__name__}",
                )

            if value not in field_schema.options:
                raise ContentValidationError(
                    field_schema.key,
                    f"Value '{value}' is not a valid option. Valid options: {field_schema.options}",
                )

    def _validate_date_field(self, field_schema: DateFieldSchema, value: Any) -> None:
        """Validate date field.

        Accepts ISO 8601 date strings (YYYY-MM-DD) or datetime objects.
        """
        if isinstance(value, datetime):
            return

        if isinstance(value, str):
            # Try parsing as ISO 8601 date
            try:
                datetime.fromisoformat(value.split("T")[0])  # Take date part only
                return
            except ValueError as e:
                raise ContentValidationError(
                    field_schema.key,
                    f"Invalid date format. Expected ISO 8601 (YYYY-MM-DD): {e}",
                ) from e

        raise ContentValidationError(
            field_schema.key,
            f"Expected date string or datetime, got {type(value).__name__}",
        )

    def _validate_datetime_field(self, field_schema: DateTimeFieldSchema, value: Any) -> None:
        """Validate datetime field.

        Accepts ISO 8601 datetime strings or datetime objects.
        """
        if isinstance(value, datetime):
            return

        if isinstance(value, str):
            # Try parsing as ISO 8601 datetime
            try:
                datetime.fromisoformat(value.replace("Z", "+00:00"))
                return
            except ValueError as e:
                raise ContentValidationError(
                    field_schema.key,
                    f"Invalid datetime format. Expected ISO 8601: {e}",
                ) from e

        raise ContentValidationError(
            field_schema.key,
            f"Expected datetime string or datetime, got {type(value).__name__}",
        )

    def _validate_color_field(self, field_schema: ColorFieldSchema, value: Any) -> None:
        """Color field: `#rrggbb` (upper or lower case); empty text means not set."""
        if not isinstance(value, str):
            raise ContentValidationError(field_schema.key, f"Expected a color as #rrggbb, got {type(value).__name__}")
        if not value.strip():
            return
        if not re.match(COLOR_PATTERN, value):
            raise ContentValidationError(field_schema.key, "Not a color. Use #rrggbb: a # and six hex digits, for example #1f6feb.")

    def _validate_emoji_field(self, field_schema: EmojiFieldSchema, value: Any) -> None:
        """Emoji field: exactly one emoji and nothing else; empty text means not set."""
        from marvin.services.emoji_text import is_one_emoji

        if not isinstance(value, str):
            raise ContentValidationError(field_schema.key, f"Expected one emoji, got {type(value).__name__}")
        if not value.strip():
            return
        if not is_one_emoji(value):
            raise ContentValidationError(field_schema.key, "Not an emoji. Use exactly one, with nothing else (no letters or spaces), for example 🧵.")

    def _validate_url_field(self, field_schema: UrlFieldSchema, value: Any) -> None:
        """Link field: a web address (http or https) or a path on the site; empty text means not set."""
        from marvin.services.link_text import link_problem

        if not isinstance(value, str):
            raise ContentValidationError(field_schema.key, f"Expected a link, got {type(value).__name__}")
        if not value.strip():
            return
        if problem := link_problem(value):
            raise ContentValidationError(field_schema.key, f"Not a link: {problem}. Use https://… or a path such as /about.")

    def _validate_email_field(self, field_schema: EmailFieldSchema, value: Any) -> None:
        """Email field: an address such as name@example.com (syntax only); empty text means not set."""
        from marvin.services.link_text import email_problem

        if not isinstance(value, str):
            raise ContentValidationError(field_schema.key, f"Expected an email address, got {type(value).__name__}")
        if not value.strip():
            return
        if problem := email_problem(value):
            raise ContentValidationError(field_schema.key, f"Not an email address: {problem}. Use name@example.com.")

    def _validate_text_list_field(self, field_schema: TextListFieldSchema, value: Any) -> None:
        """Text list field: a list of short, non-empty texts within the field's count and length limits, with no repeats unless allowed."""
        key = field_schema.key
        if not isinstance(value, list):
            raise ContentValidationError(key, f"Expected a list of texts, got {type(value).__name__}")
        seen: set[str] = set()
        for item in value:
            if not isinstance(item, str):
                raise ContentValidationError(key, f"Each item must be text, got {type(item).__name__}")
            if not item.strip() or item != item.strip() or "\n" in item or "\r" in item:
                raise ContentValidationError(key, "Each item must be one line of text with nothing empty and no space around it")
            if len(item) > field_schema.max_length:
                raise ContentValidationError(key, f"An item is longer than {field_schema.max_length} characters: {item[:20]}…")
            if field_schema.unique:
                folded = item.casefold()
                if folded in seen:
                    raise ContentValidationError(key, f"'{item}' is in the list twice")
                seen.add(folded)
        if field_schema.min is not None and len(value) < field_schema.min:
            raise ContentValidationError(key, f"Needs at least {field_schema.min} item{'' if field_schema.min == 1 else 's'}")
        if field_schema.max is not None and len(value) > field_schema.max:
            raise ContentValidationError(key, f"Takes at most {field_schema.max} item{'' if field_schema.max == 1 else 's'}")

    def _validate_color_list_field(self, field_schema: ColorListFieldSchema, value: Any) -> None:
        """Color list field: a list of `#rrggbb` colors within the field's count limits, with no repeats unless allowed."""
        key = field_schema.key
        if not isinstance(value, list):
            raise ContentValidationError(key, f"Expected a list of colors, got {type(value).__name__}")
        seen: set[str] = set()
        for item in value:
            if not isinstance(item, str):
                raise ContentValidationError(key, f"Each color must be text like #1f6feb, got {type(item).__name__}")
            if not re.match(COLOR_PATTERN, item):
                raise ContentValidationError(key, f"'{item[:20]}' is not a color. Use #rrggbb: a # and six hex digits, for example #1f6feb.")
            if field_schema.unique:
                folded = item.lower()
                if folded in seen:
                    raise ContentValidationError(key, f"{item} is in the palette twice")
                seen.add(folded)
        if field_schema.min is not None and len(value) < field_schema.min:
            raise ContentValidationError(key, f"Needs at least {field_schema.min} color{'' if field_schema.min == 1 else 's'}")
        if field_schema.max is not None and len(value) > field_schema.max:
            raise ContentValidationError(key, f"Takes at most {field_schema.max} color{'' if field_schema.max == 1 else 's'}")

    def _validate_location_field(self, field_schema: LocationFieldSchema, value: Any) -> None:
        """Location field: a place, `{"lat", "lng"}` in degrees and at most a one-line `name`."""
        from marvin.services.places import place_problem

        if problem := place_problem(value):
            raise ContentValidationError(field_schema.key, problem)

    def _validate_person_field(self, field_schema: PersonFieldSchema, value: Any) -> None:
        """Person field: a member's user id (a UUID as text). That the member belongs to the workspace is checked where the entry is saved."""
        from marvin.services.people import person_problem

        if problem := person_problem(value):
            raise ContentValidationError(field_schema.key, problem)

    def _validate_table_field(self, field_schema: TableFieldSchema, value: Any) -> None:
        """Table field: a list of rows within the field's row limits; each row an object whose cells each pass their column's own check.

        A key in a row that is not a column is left alone (a column removed later leaves its cells in every saved row, and refusing them would lock
        those entries). An empty cell (missing or null) is fine unless its column is required.
        """
        key = field_schema.key
        if not isinstance(value, list):
            raise ContentValidationError(key, f"Expected a list of rows, got {type(value).__name__}")
        if len(value) > field_schema.max_rows:
            raise ContentValidationError(key, f"Takes at most {field_schema.max_rows} row{'' if field_schema.max_rows == 1 else 's'}")
        needed = max(field_schema.min_rows or 0, 1 if field_schema.required else 0)
        if len(value) < needed:
            raise ContentValidationError(key, f"Needs at least {needed} row{'' if needed == 1 else 's'}")
        for number, row in enumerate(value, start=1):
            if not isinstance(row, dict):
                raise ContentValidationError(key, f"Row {number} must be an object with a cell for each column, got {type(row).__name__}")
            for column in field_schema.columns:
                cell = row.get(column.key)
                if cell is None:
                    if column.required:
                        raise ContentValidationError(key, f"Row {number}, '{column.label}': this cell is required")
                    continue
                try:
                    self.validate_field(column, cell)
                except ContentValidationError as problem:
                    raise ContentValidationError(key, f"Row {number}, '{column.label}': {problem.message}") from problem

    def _validate_duration_field(self, field_schema: DurationFieldSchema, value: Any) -> None:
        """Duration field: a number of seconds, 0 or more, within the field's shortest and longest."""
        key = field_schema.key
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ContentValidationError(key, f"Expected a number of seconds, got {type(value).__name__}")
        if value != value or value in (float("inf"), float("-inf")):
            raise ContentValidationError(key, "Expected a number of seconds, not infinity or not-a-number")
        if value < 0:
            raise ContentValidationError(key, "A length of time cannot be negative")
        if field_schema.min is not None and value < field_schema.min:
            raise ContentValidationError(key, f"At least {field_schema.min:g} seconds")
        if field_schema.max is not None and value > field_schema.max:
            raise ContentValidationError(key, f"At most {field_schema.max:g} seconds")

    def _validate_money_field(self, field_schema: MoneyFieldSchema, value: Any) -> None:
        """Money field: a plain number in the field's currency, with no more decimals than that currency has, inside the limits."""
        from marvin.services.currencies import amount_problem

        key = field_schema.key
        if problem := amount_problem(value, field_schema.currency):
            raise ContentValidationError(key, problem)
        if field_schema.min is not None and value < field_schema.min:
            raise ContentValidationError(key, f"Amount {value} {field_schema.currency} is less than the minimum {field_schema.min}")
        if field_schema.max is not None and value > field_schema.max:
            raise ContentValidationError(key, f"Amount {value} {field_schema.currency} exceeds the maximum {field_schema.max}")

    def _validate_rating_field(self, field_schema: RatingFieldSchema, value: Any) -> None:
        """Rating field: a whole number from 1 to the field's number of stars."""
        key = field_schema.key
        if isinstance(value, bool) or not isinstance(value, int):
            raise ContentValidationError(key, f"Expected a whole number from 1 to {field_schema.max}, got {type(value).__name__}")
        if not 1 <= value <= field_schema.max:
            raise ContentValidationError(key, f"A rating is from 1 to {field_schema.max}, not {value}")

    def _validate_json_field(self, field_schema: JsonFieldSchema, value: Any) -> None:
        """Validate JSON field.

        Accepts any JSON-serializable value (dict, list, string, number, bool, null).
        No strict type checking - free-form JSON.
        """
        # Any value is valid for JSON field
        # Python dict/list/str/int/float/bool/None all serialize to JSON
        pass


def validate_entry_content(
    schema_definition: EntryTypeSchemaDefinition,
    data_json: dict[str, Any],
) -> None:
    """Helper function to validate entry content.

    Args:
        schema_definition: The entry type's schema definition
        data_json: The entry's content data to validate

    Raises:
        ContentValidationError: If validation fails
    """
    validator = ContentValidator()
    validator.validate_content(schema_definition, data_json)


def is_filled(value: Any) -> bool:
    """Whether a field holds something: None, an empty or blank text, and an empty list or object hold nothing."""
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, list | tuple):
        return any(is_filled(v) for v in value)
    if isinstance(value, dict):
        return bool(value)
    return True


def exclusive_conflict(schema_definition: EntryTypeSchemaDefinition, data: dict[str, Any], before: dict[str, Any] | None = None) -> str | None:
    """The refusal, in words, when this write leaves both fields of an ``exclusive_with`` pair filled and they were not both filled
    before it (``before``: the entry as stored; None for a new one). None when the write may go ahead. An entry that already holds
    both (saved before the rule) can still be saved with them as they are: only a write that fills the second is refused."""
    before = before or {}
    for a, b in schema_definition.exclusive_pairs():
        had_a, had_b = is_filled(before.get(a.key)), is_filled(before.get(b.key))
        if not (is_filled(data.get(a.key)) and is_filled(data.get(b.key))) or (had_a and had_b):
            continue
        if not (had_a or had_b):
            return (
                f"“{a.label}” ({a.key}) and “{b.label}” ({b.key}) take one or the other, and this would fill both. Clear one of them and save again."
            )
        held, new = (a, b) if had_a else (b, a)
        return (
            f"“{held.label}” ({held.key}) already holds something, and “{new.label}” ({new.key}) is used instead of it, not with it. "
            f"Clear “{held.label}” first, then fill “{new.label}”."
        )
    return None
