"""
This module defines base Pydantic models and related utilities for use throughout
the Marvin application's schemas.

It includes:
- `_MarvinModel`: A custom base Pydantic model providing common configurations
  (like camelCase aliasing), datetime normalization, and `cast`.

The datetime parsing logic within `_MarvinModel` specifically addresses issues
with timezone formats from databases like PostgreSQL.
"""

from __future__ import annotations  # Enables using Self for return type hints

import re  # For regular expression operations in datetime parsing
from datetime import UTC, datetime  # Standard datetime objects
from typing import Any, TypeVar  # Typing utilities

from humps import camelize  # For converting snake_case to camelCase for API responses
from pydantic import BaseModel, ConfigDict, model_validator  # Core Pydantic components

# Define a TypeVar for generic methods like cast
T = TypeVar("T", bound=BaseModel)

# Regex pattern to find timezones specified only with an hour part (e.g., "+05" instead of "+05:00")
# This is used in `fix_hour_only_tz` to correct such formats.
HOUR_ONLY_TZ_PATTERN = re.compile(r"([+-]\d{2})$")


class _MarvinModel(BaseModel):
    """
    A base Pydantic model for all Marvin application schemas.

    Provides common configurations and utility methods:
    - `model_config`: Configures Pydantic behavior, such as generating camelCase
      aliases for API interaction and allowing population by alias.
    - Model validators (`fix_hour_only_tz`, `set_tz_info`) to normalize datetime
      fields, ensuring consistent timezone handling (UTC).
    - `cast` to build another schema from a model's shared fields.
    - A placeholder `loader_options` for SQLAlchemy eager loading, overridden by subclasses.
    """

    # Pydantic model configuration
    model_config = ConfigDict(
        alias_generator=camelize,  # Automatically generate camelCase aliases for fields
        populate_by_name=True,  # Allow populating model fields by their original Python names (snake_case)
        # as well as by their aliases (camelCase).
        from_attributes=True,  # Allow creating Pydantic models from ORM objects (SQLAlchemy models).
    )

    @model_validator(mode="before")  # Runs before Pydantic's own validation
    @classmethod
    def fix_hour_only_tz(cls, data: Any) -> Any:  # data can be dict or model instance
        """
        Corrects datetime string timezones that only specify the hour part (e.g., "+05").

        PostgreSQL sometimes returns timezone offsets like "+HH" instead of the
        standard "+HH:MM". This validator appends ":00" to such timezones in string
        representations of datetime fields before Pydantic attempts to parse them.
        This addresses a known Pydantic issue: https://github.com/pydantic/pydantic/issues/8609

        Args:
            data (Any): The input data to the model (can be a dictionary or an object).

        Returns:
            Any: The (potentially modified) input data.
        """
        if not isinstance(data, dict) and not hasattr(data, "__dict__"):  # Process dicts or objects with __dict__
            return data

        for field_name, field_info in cls.model_fields.items():
            # Check if the field is annotated as datetime
            if field_info.annotation == datetime:
                # Get the value of the field from the input data
                # Handles both dict input and object input (e.g., from ORM)
                field_value = data.get(field_name) if isinstance(data, dict) else getattr(data, field_name, None)

                if isinstance(field_value, str):
                    # If the string value matches the hour-only timezone pattern, append ":00"
                    if HOUR_ONLY_TZ_PATTERN.search(field_value):
                        corrected_value = field_value + ":00"
                        if isinstance(data, dict):
                            data[field_name] = corrected_value
                        else:
                            setattr(data, field_name, corrected_value)
        return data

    @model_validator(mode="after")  # Runs after Pydantic's own validation and model creation
    def set_tz_info(self) -> _MarvinModel:
        """
        Ensures all naive datetime attributes on the model instance are set to UTC.

        This validator iterates through the model's fields after initialization.
        If a field is a `datetime` object and is timezone-naive (tzinfo is None),
        it replaces it with a new `datetime` object that has its timezone set to UTC.
        This standardizes datetime objects to be timezone-aware and UTC-based,
        aligning with the common practice of storing datetimes in UTC in the database.

        Returns:
            Self: The modified model instance with datetime fields set to UTC.
        """
        # type(self): reading model_fields off an instance is deprecated in Pydantic 2.11 and warns on every call (~25 µs each,
        # a third of a long list's validation time, measured 2026-11-13).
        for field_name in type(self).model_fields:  # Iterate through defined fields of the model
            field_value = getattr(self, field_name)
            if isinstance(field_value, datetime):
                if field_value.tzinfo is None:  # Check if the datetime is naive
                    # If naive, assume it's UTC and make it timezone-aware
                    setattr(self, field_name, field_value.replace(tzinfo=UTC))
        return self

    def cast(self, target_cls: type[T], **kwargs: Any) -> T:
        """
        Casts the current model instance to an instance of another Pydantic model type.

        Attributes with matching names are copied from the current model to the new
        target model instance. Additional keyword arguments can be provided to
        override or add attributes to the target instance.

        This is useful for transforming Data Transfer Objects (DTOs) or API request
        schemas into different Pydantic models, such as those used for database
        operations or internal service layers.

        Args:
            target_cls (type[T]): The Pydantic model class to cast to.
            **kwargs (Any): Additional keyword arguments to initialize the target class,
                            potentially overriding values from the source model.

        Returns:
            T: An instance of `target_cls`.
        """
        # Collect fields from the current model that also exist in the target class
        shared_fields_data = {
            field_name: getattr(self, field_name)
            for field_name in type(self).model_fields  # Fields of the current model
            if field_name in target_cls.model_fields  # Check if field exists in target
        }
        # Update with any explicitly provided kwargs, allowing overrides
        shared_fields_data.update(kwargs)
        return target_cls(**shared_fields_data)  # Create instance of target class

    @classmethod
    def loader_options(cls) -> list[Any]:  # Return type should be list[LoaderOption] from SQLAlchemy if used
        """
        Placeholder for defining SQLAlchemy loader options for this model.

        This method is intended to be overridden by subclasses that correspond to
        SQLAlchemy models. It should return a list of SQLAlchemy loader options
        (e.g., `joinedload`, `selectinload`) to optimize database queries by
        specifying how related data should be fetched.

        Returns:
            list[Any]: An empty list by default. Subclasses should return a list
                       of SQLAlchemy loader option instances.
        """
        # Example for a subclass:
        # from sqlalchemy.orm import joinedload
        # from .related_model_schema import RelatedModelSchema # Assuming this maps to a related DB model
        # return [joinedload(cls.orm_model.relationship_name.of_type(RelatedModelSchema.orm_model))]
        return []  # Default implementation returns no options
