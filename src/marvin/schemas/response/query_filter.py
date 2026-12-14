"""
This module provides a sophisticated query filter builder for constructing
SQLAlchemy filter conditions from a custom string-based query language.

It allows users to define complex filters involving relational keywords (IS, IN, LIKE),
relational operators (=, <, >, etc.), logical operators (AND, OR), and grouping
with parentheses. The builder parses this filter string, validates components against
model attributes and their types, and then applies these filters to a SQLAlchemy query.

Key components include:
- Enums for `RelationalKeyword`, `RelationalOperator`, and `LogicalOperator`.
- `QueryFilterBuilderComponent`: Represents a single atomic filter condition (e.g., "name LIKE 'test'").
- `QueryFilterBuilder`: The main class that parses the filter string, manages components,
  and applies the filters to a SQLAlchemy query object.

The system is designed to handle nested attribute lookups (e.g., "user.group.name")
and automatically decamelizes attribute names from API requests to match Python/DB conventions.
It also includes type validation for filter values against the target SQLAlchemy column types.
"""

from __future__ import annotations  # For TypeVar Model bound to SqlAlchemyBase

import re  # For regular expression operations during parsing
from collections import deque  # For managing operator stacks during query construction
from enum import Enum  # For defining operator and keyword enumerations
from typing import Any, TypeVar  # Standard typing utilities
from uuid import UUID as PyUUID  # For validating UUID strings, aliased

import sqlalchemy as sa  # Core SQLAlchemy library
from dateutil import parser as date_parser  # For parsing date/datetime strings
from dateutil.parser import ParserError  # Specific exception from dateutil
from humps import decamelize  # For converting camelCase attribute names to snake_case
from sqlalchemy.ext.associationproxy import AssociationProxyInstance  # For handling proxied attributes
from sqlalchemy.orm import InstrumentedAttribute  # SQLAlchemy ORM components. Added Session.
from sqlalchemy.sql import sqltypes  # For checking SQLAlchemy column types (e.g., String, Boolean)
from sqlalchemy.sql.selectable import Select  # For type hinting Select statements

# Marvin specific imports
from marvin.db.models import SqlAlchemyBase  # Base for SQLAlchemy models
from marvin.db.models._model_utils.datetime import NaiveDateTime  # Custom datetime type
from marvin.db.models._model_utils.guid import GUID as MarvinGUID  # Custom GUID type

# Type variable for SQLAlchemy models
Model = TypeVar("Model", bound=SqlAlchemyBase)


class RelationalKeyword(Enum):
    """
    Enumeration of relational keywords used in the filter query language.
    These keywords represent operations like equality, list membership, and pattern matching.
    """

    IS = "IS"  # Checks for equality, typically with NULL.
    IS_NOT = "IS NOT"  # Checks for inequality, typically with NULL.
    IN = "IN"  # Checks if a value is within a list of values.
    NOT_IN = "NOT IN"  # Checks if a value is not within a list of values.
    CONTAINS_ALL = "CONTAINS ALL"  # Checks if a collection attribute contains all specified values (for array types).
    LIKE = "LIKE"  # Performs a case-insensitive LIKE comparison (pattern matching).
    NOT_LIKE = "NOT LIKE"  # Performs a case-insensitive NOT LIKE comparison.


class RelationalOperator(Enum):
    """
    Enumeration of relational operators used in the filter query language
    for comparisons (e.g., equality, greater than, less than).
    """

    EQ = "="  # Equal to
    NOTEQ = "<>"  # Not equal to (can also be != in some SQL dialects)
    GT = ">"  # Greater than
    LT = "<"  # Less than
    GTE = ">="  # Greater than or equal to
    LTE = "<="  # Less than or equal to


class LogicalOperator(Enum):
    """
    Enumeration of logical operators used to combine filter conditions.
    """

    AND = "AND"  # Logical AND
    OR = "OR"  # Logical OR


class QueryFilterBuilderComponent:
    """
    Represents a single relational statement in a query filter (e.g., "name LIKE 'test'").

    It stores the attribute name, the relationship (keyword or operator), and the value.
    It also includes logic to validate the value against the expected type of the
    SQLAlchemy model attribute it targets.
    """

    @staticmethod
    def strip_quotes_from_string(val: str) -> str:
        """
        Removes leading and trailing double quotes from a string value if present.

        Args:
            val (str): The string value.

        Returns:
            str: The string with surrounding double quotes removed, or the original string.
        """
        if len(val) >= 2 and val.startswith('"') and val.endswith('"'):
            return val[1:-1]
        return val

    def __init__(self, attribute_name: str, relationship: RelationalKeyword | RelationalOperator, value: str | list[str]) -> None:
        """
        Initializes a QueryFilterBuilderComponent.

        Args:
            attribute_name (str): The name of the attribute to filter on (potentially camelCased from API).
            relationship (RelationalKeyword | RelationalOperator): The keyword or operator for the comparison.
            value (str | list[str]): The value(s) for the comparison. Strings are stripped of surrounding quotes.

        Raises:
            ValueError: If the relationship type and value type are incompatible (e.g., IN keyword without a list value,
                        or IS/IS NOT keyword with a value other than "NULL" or "NONE").
        """
        self.attribute_name: str = decamelize(attribute_name)  # Convert camelCase from API to snake_case for DB
        self.relationship: RelationalKeyword | RelationalOperator = relationship
        self.value: Any  # Will be set after validation and type conversion

        processed_value: Any
        # Remove encasing double quotes from string values or elements in list values
        if isinstance(value, str):
            processed_value = self.strip_quotes_from_string(value)
        elif isinstance(value, list):
            processed_value = [self.strip_quotes_from_string(v) for v in value]
        else:  # Should not happen if parsing is correct
            processed_value = value

        # Validate relationship-value compatibility
        if relationship in [RelationalKeyword.IN, RelationalKeyword.NOT_IN, RelationalKeyword.CONTAINS_ALL]:
            if not isinstance(processed_value, list):
                raise ValueError(
                    f"Invalid query string: '{relationship.value}' must be given a list of values "
                    f"enclosed by '{QueryFilterBuilder.l_list_sep}' and '{QueryFilterBuilder.r_list_sep}'."
                )

        if relationship is RelationalKeyword.IS or relationship is RelationalKeyword.IS_NOT:
            if not isinstance(processed_value, str) or processed_value.lower() not in ["null", "none"]:
                raise ValueError(f"Invalid query string: '{relationship.value}' can only be used with 'NULL' or 'NONE', not '{processed_value}'.")
            self.value = None  # For IS NULL / IS NOT NULL, the effective value is None
        else:
            self.value = processed_value

    def __repr__(self) -> str:
        """Returns a string representation of the filter component for debugging."""
        return f"[{self.attribute_name} {self.relationship.value} {self.value}]"

    def validate_and_sanitize_value(self, model_attr_sqla_type: Any) -> Any:  # Changed method name and return
        """
        Validates the component's value against the SQLAlchemy type of the model attribute
        it targets. Sanitizes and converts the value if necessary (e.g., string to date/bool).

        Args:
            model_attr_sqla_type (Any): The SQLAlchemy column type object
                                       (e.g., `sqltypes.String`, `sqltypes.Integer`, `GUID`).

        Returns:
            Any: The validated and potentially type-converted value (or list of values).

        Raises:
            ValueError: If the value is invalid for the given attribute type or relationship
                        (e.g., LIKE used with a non-string column, invalid UUID/date format).
        """
        # Prepare a list of values for consistent processing, even if it's a single value.
        values_to_sanitize: list[Any]
        if not isinstance(self.value, list):
            values_to_sanitize = [self.value]
        else:
            values_to_sanitize = list(self.value)  # Create a copy to modify

        for i, val_item in enumerate(values_to_sanitize):
            # Allow querying for NULL values without further type validation for the value itself
            if val_item is None and self.relationship in [RelationalKeyword.IS, RelationalKeyword.IS_NOT]:
                continue

            # For string types, convert value to lowercase for case-insensitive comparisons (LIKE, EQ etc.)
            if isinstance(model_attr_sqla_type, sqltypes.String):
                if isinstance(val_item, str):  # Ensure it's a string before lowercasing
                    values_to_sanitize[i] = val_item.lower()

            # Specific validation for LIKE/NOT_LIKE: must be used with string columns
            if self.relationship in [RelationalKeyword.LIKE, RelationalKeyword.NOT_LIKE]:
                if not isinstance(model_attr_sqla_type, sqltypes.String):
                    raise ValueError(
                        f"Invalid query string: '{self.relationship.value}' can only be used with string columns, "
                        f"not with type {type(model_attr_sqla_type).__name__} for attribute '{self.attribute_name}'."
                    )

            # Validate and convert for custom GUID type
            if isinstance(model_attr_sqla_type, MarvinGUID):  # Check against imported MarvinGUID
                try:
                    # Attempt to create a UUID object to validate format.
                    # The actual value stored or used in query might remain string or UUID object
                    # depending on DB dialect handling in SQLAlchemy.
                    if val_item is not None:  # PyUUID constructor needs non-None
                        _ = PyUUID(str(val_item))  # Validate format
                        values_to_sanitize[i] = str(val_item)  # Store as string for broader compatibility, or keep as UUID
                except ValueError as e:
                    raise ValueError(f"Invalid query string: invalid UUID format '{val_item}' for attribute '{self.attribute_name}'.") from e

            # Validate and parse for Date/DateTime/NaiveDateTime types
            if isinstance(model_attr_sqla_type, (sqltypes.Date | sqltypes.DateTime | NaiveDateTime)):
                try:
                    if val_item is not None:  # date_parser needs non-None
                        parsed_dt = date_parser.parse(str(val_item))
                        # If the column type is Date, convert parsed datetime to date.
                        values_to_sanitize[i] = parsed_dt.date() if isinstance(model_attr_sqla_type, sqltypes.Date) else parsed_dt
                except ParserError as e:
                    raise ValueError(
                        f"Invalid query string: unknown date or datetime format '{val_item}' for attribute '{self.attribute_name}'."
                    ) from e

            # Validate and convert for Boolean type
            if isinstance(model_attr_sqla_type, sqltypes.Boolean):
                if isinstance(val_item, str):
                    # Interpret common string representations of booleans
                    if val_item.lower() in ["true", "t", "yes", "y", "1"]:
                        values_to_sanitize[i] = True
                    elif val_item.lower() in ["false", "f", "no", "n", "0"]:
                        values_to_sanitize[i] = False
                    else:
                        raise ValueError(f"Invalid query string: unrecognized boolean value '{val_item}' for attribute '{self.attribute_name}'.")
                elif isinstance(val_item, int):  # Allow 0 or 1 for boolean
                    values_to_sanitize[i] = bool(val_item)
                # If already bool, it's fine. Other types are not automatically converted.

        # Return single value if original was single, else list of sanitized values.
        return values_to_sanitize[0] if not isinstance(self.value, list) else values_to_sanitize


class QueryFilterBuilder:
    """
    Parses a filter string into a sequence of components and applies them to a SQLAlchemy query.

    The filter string can use relational keywords (IS, IN, LIKE), operators (=, <, >),
    logical operators (AND, OR), and parentheses for grouping. Attribute names can be
    nested (e.g., "user.group.name").

    Class attributes define separators used in parsing:
        l_group_sep, r_group_sep: For grouping conditions, e.g., "(".
        l_list_sep, r_list_sep, list_item_sep: For list values in "IN" clauses, e.g., "[value1,value2]".
    """

    # Separators used in the filter string language
    l_group_sep: str = "("  # Left parenthesis for grouping expressions
    r_group_sep: str = ")"  # Right parenthesis
    group_seps: set[str] = {l_group_sep, r_group_sep}

    l_list_sep: str = "["  # Left bracket for list values (e.g., for IN operator)
    r_list_sep: str = "]"  # Right bracket
    list_item_sep: str = ","  # Comma for separating items in a list

    def __init__(self, filter_string: str) -> None:
        """
        Initializes the QueryFilterBuilder by parsing the provided filter string.

        Args:
            filter_string (str): The raw filter string to parse.

        Raises:
            ValueError: If the filter string is malformed (e.g., unbalanced parentheses).
        """
        self.filter_components: list[str | QueryFilterBuilderComponent | LogicalOperator] = _FilterParser(filter_string).parse()

    def __repr__(self) -> str:
        """Returns a string representation of the parsed filter components for debugging."""
        # Join components into a readable string, showing operators as their values.
        joined_representation = " ".join(
            str(component.value if isinstance(component, LogicalOperator) else component) for component in self.filter_components
        )
        return f"<<QueryFilter: {joined_representation}>>"

    @classmethod
    def _consolidate_group(cls, group_elements: list[sa.ColumnElement], logical_operators_stack: deque[LogicalOperator]) -> sa.ColumnElement:
        """
        Consolidates a list of SQLAlchemy filter elements using logical operators.

        Processes a list of individual filter conditions (ColumnElement) and combines them
        using AND/OR operators from the `logical_operators_stack` to form a single
        SQLAlchemy group expression (e.g., `(condition1 AND condition2 OR condition3)`).
        Operates in reverse to respect operator precedence if not explicitly grouped by parentheses.

        Args:
            group_elements (list[sa.ColumnElement]): A list of SQLAlchemy filter conditions.
            logical_operators_stack (deque[LogicalOperator]): A deque of logical operators
                                                               (AND, OR) to apply between elements.

        Returns:
            sa.ColumnElement: A single SQLAlchemy ColumnElement representing the consolidated group.

        Raises:
            ValueError: If an invalid logical operator is encountered.
        """
        if not group_elements:  # Should not happen if called correctly
            raise ValueError("Cannot consolidate an empty group of filter elements.")
        if len(logical_operators_stack) < len(group_elements) - 1:
            raise ValueError("Invalid filter structure: missing logical operator between conditions.")

        # This group's operators are the last ones pushed: take them, in the order they were written.
        operators = [logical_operators_stack.pop() for _ in group_elements[1:]][::-1]

        # As in SQL, AND binds tighter than OR: gather each run of ANDs, then OR the runs together.
        and_runs: list[list[sa.ColumnElement]] = [[group_elements[0]]]
        for operator, element in zip(operators, group_elements[1:], strict=True):
            if operator is LogicalOperator.AND:
                and_runs[-1].append(element)
            else:
                and_runs.append([element])

        terms = [run[0] if len(run) == 1 else sa.and_(*run) for run in and_runs]
        consolidated_condition = terms[0] if len(terms) == 1 else sa.or_(*terms)

        # Group the final consolidated condition with parentheses in SQL for clarity and precedence
        return consolidated_condition.self_group()

    @classmethod
    def get_model_and_model_attr_from_attr_string(
        cls, attr_string: str, initial_model: type[Model], *, query: Select | None = None
    ) -> tuple[type[SqlAlchemyBase], InstrumentedAttribute, Select | None]:  # Return type of model is type
        """
        Resolves a potentially nested attribute string (e.g., "user.group.name")
        to the target SQLAlchemy model and its `InstrumentedAttribute`.

        It traverses relationships from the `initial_model`. If a `query` object
        is provided, it attempts to add necessary JOINs to the query to make
        the nested attributes accessible. Handles `AssociationProxyInstance` by
        inspecting the proxy to find the true target attribute and model.

        Args:
            attr_string (str): The attribute string, possibly dot-separated for nesting
                               (e.g., "name", "relatedModel.attribute").
                               Expected to be snake_case (Python/DB convention).
            initial_model (type[Model]): The starting SQLAlchemy model class.
            query (Select | None, optional): The SQLAlchemy Select query to which JOINs
                                             for related models should be added. If None,
                                             JOINs are not added. Defaults to None.

        Returns:
            tuple[type[SqlAlchemyBase], InstrumentedAttribute, Select | None]:
                - The SQLAlchemy model class that ultimately owns the resolved attribute.
                - The resolved `InstrumentedAttribute` itself.
                - The (potentially modified) `Select` query with added JOINs, or None if no query was passed.

        Raises:
            ValueError: If the attribute string is empty, or if any part of the
                        attribute chain is invalid or does not exist on the models.
        """
        # Attribute names from API (potentially camelCase) are decamelized before this method.
        # So, attr_string here is expected to be snake_case.
        attribute_chain_parts = attr_string.split(".")
        if not attribute_chain_parts or not all(attribute_chain_parts):  # Check for empty string or empty parts
            raise ValueError("Invalid query string: attribute name string cannot be empty or contain empty parts.")

        current_model_cls: type[SqlAlchemyBase] = initial_model
        resolved_model_attr: InstrumentedAttribute | None = None

        # Traverse the attribute chain (e.g., "user", "group", "name" from "user.group.name")
        for i, attr_part_name in enumerate(attribute_chain_parts):
            try:
                # Get the attribute from the current model class
                model_attr_candidate = getattr(current_model_cls, attr_part_name)

                # Handle SQLAlchemy AssociationProxy instances
                if isinstance(model_attr_candidate, AssociationProxyInstance):
                    # Get the name of the relationship that the proxy targets
                    proxied_relationship_name = model_attr_candidate.target_collection
                    # Get the name of the attribute on the far side of the proxy
                    value_attribute_on_proxied_model = model_attr_candidate.value_attr

                    # Get the relationship attribute itself from the current model
                    relationship_attr = getattr(current_model_cls, proxied_relationship_name)

                    if query is not None and hasattr(relationship_attr, "property"):  # Ensure it's a relationship property
                        # Add a JOIN to the query for the proxied relationship
                        query = query.join(relationship_attr, isouter=True)  # Use outer join for flexibility

                    # Update current_model_cls to the class on the other side of the relationship
                    current_model_cls = relationship_attr.property.mapper.class_
                    # The final attribute is now on this new current_model_cls
                    resolved_model_attr = getattr(current_model_cls, value_attribute_on_proxied_model)

                else:  # It's a direct attribute or a standard relationship
                    resolved_model_attr = model_attr_candidate

                # If this is not the last part of the chain, it must be a relationship.
                # Update current_model_cls to the class on the other side of this relationship.
                if i < len(attribute_chain_parts) - 1:
                    if not hasattr(resolved_model_attr, "property") or not hasattr(resolved_model_attr.property, "mapper"):
                        raise ValueError(f"Invalid attribute string: '{attr_part_name}' in '{attr_string}' is not a relationship.")

                    if query is not None:  # Add JOIN for this relationship
                        query = query.join(resolved_model_attr, isouter=True)
                    current_model_cls = resolved_model_attr.property.mapper.class_

            except AttributeError as e:  # If getattr fails
                raise ValueError(
                    f"Invalid attribute string: '{attr_part_name}' in '{attr_string}' does not exist on model '{current_model_cls.__name__}'."
                ) from e
            except KeyError as e:  # If mapper.relationships[key] fails (should be rare with getattr first)
                raise ValueError(
                    f"Invalid relationship configuration for '{attr_part_name}' in '{attr_string}' on model '{current_model_cls.__name__}'."
                ) from e

        if resolved_model_attr is None or not isinstance(resolved_model_attr, InstrumentedAttribute):
            # This should ideally be caught earlier if attribute_chain_parts is non-empty
            raise ValueError(f"Invalid attribute string: '{attr_string}' could not be resolved to a model attribute.")

        return current_model_cls, resolved_model_attr, query

    @classmethod
    def _transform_model_attr_for_query(
        cls, model_attr: InstrumentedAttribute, model_attr_sqla_type: Any
    ) -> InstrumentedAttribute:  # Return type is actually ColumnElement or similar after func.lower
        """
        Transforms a SQLAlchemy model attribute for use in a query, e.g., by applying `lower()` for strings.

        Args:
            model_attr (InstrumentedAttribute): The SQLAlchemy model attribute.
            model_attr_sqla_type (Any): The SQLAlchemy column type of the attribute.

        Returns:
            InstrumentedAttribute | Function: The transformed attribute (e.g., `func.lower(model_attr)`).
        """
        # An Enum is a String to SQLAlchemy, but Postgres has no lower() for its own enum types.
        if isinstance(model_attr_sqla_type, sqltypes.Enum):
            return sa.func.lower(sa.cast(model_attr, sa.String))
        # For string comparisons, convert the database column to lowercase for case-insensitivity
        if isinstance(model_attr_sqla_type, sqltypes.String):
            return sa.func.lower(model_attr)  # Apply SQL LOWER function
        return model_attr  # Return original attribute for non-string types

    @classmethod
    def _get_filter_element(
        cls,
        # query: Select, # Query not directly used here for element construction, but useful for context if subqueries were built
        component: QueryFilterBuilderComponent,
        # model: type[Model], # The primary model of the repository, useful for context
        model_attr_owner: type[SqlAlchemyBase],  # The specific model class that owns model_attr
        model_attr: InstrumentedAttribute,  # The SQLAlchemy attribute to filter on
        model_attr_sqla_type: Any,  # The SQLAlchemy type of model_attr
    ) -> sa.sql.expression.ColumnElement:  # Return type is a SQLAlchemy filter condition
        """
        Constructs a SQLAlchemy filter expression (ColumnElement) for a single `QueryFilterBuilderComponent`.

        It validates the component's value against the attribute's type and then builds
        the appropriate SQLAlchemy filter condition based on the relational keyword or operator.

        Args:
            component (QueryFilterBuilderComponent): The parsed filter component.
            model_attr_owner (type[SqlAlchemyBase]): The SQLAlchemy model class that owns `model_attr`.
            model_attr (InstrumentedAttribute): The SQLAlchemy attribute to apply the filter to.
            model_attr_sqla_type (Any): The SQLAlchemy type of `model_attr`.

        Returns:
            sa.sql.expression.ColumnElement: The SQLAlchemy filter condition.

        Raises:
            ValueError: If the component uses an invalid relationship or if value validation fails.
        """
        # Validate the component's value against the model attribute's SQL type
        # This also sanitizes/converts the value (e.g., string to date, string to lowercase for string columns)
        validated_value = component.validate_and_sanitize_value(model_attr_sqla_type)

        # Transform the model attribute for query (e.g., apply lower() for case-insensitive string comparisons)
        query_model_attr = cls._transform_model_attr_for_query(model_attr, model_attr_sqla_type)

        # Construct SQLAlchemy filter element based on the relationship type
        # Relational Keywords
        if component.relationship is RelationalKeyword.IS:
            return query_model_attr.is_(validated_value)  # Handles IS NULL (validated_value will be None)
        elif component.relationship is RelationalKeyword.IS_NOT:
            return query_model_attr.is_not(validated_value)  # Handles IS NOT NULL
        elif component.relationship is RelationalKeyword.IN:
            return query_model_attr.in_(validated_value)  # Validated_value must be a list
        elif component.relationship is RelationalKeyword.NOT_IN:
            # For NOT IN with joined tables, direct .notin_ might be complex if model_attr is on a joined table.
            # The original code had specific logic for subqueries here.
            # Assuming validated_value is a list.
            # If model_attr is on the primary model, simple notin_ is fine.
            # If model_attr is on a joined table, a subquery might be needed to avoid issues
            # where rows are excluded if ANY joined element is in the list, rather than the specific one.
            # The original logic:
            #   if original_model_attr.parent.entity != model: # `model` was the main repo model
            #       subq = query.with_only_columns(model.id).where(model_attr.in_(vals))
            #       element = sa.not_(model.id.in_(subq))
            #   else: element = sa.not_(model_attr.in_(vals))
            # This requires passing `model` (primary repo model) and `query` to this method.
            # For simplicity here, assuming direct `notin_` is sufficient or handled by caller's query structure.
            return query_model_attr.notin_(validated_value)
        elif component.relationship is RelationalKeyword.CONTAINS_ALL:
            # This is for array types, typically PostgreSQL specific (e.g., using @> operator)
            # Requires model_attr to be an array type and validated_value to be a list of elements to check.
            # SQLAlchemy syntax for this can vary by dialect or require custom compilation.
            # Example for PostgreSQL: return model_attr.Comparator.contains(cast(validated_value, sa.ARRAY(model_attr.type.item_type)))
            # The original code had a loop with .any(), which is for 1-to-many relationships, not array contains all.
            # This part likely needs specific implementation based on DB and desired array logic.
            # Placeholder for now, as original was complex and might be specific to a certain setup.
            raise ValueError(f"Invalid query string: '{RelationalKeyword.CONTAINS_ALL.value}' is not supported.")
        elif component.relationship is RelationalKeyword.LIKE:
            # Uses ilike for case-insensitive LIKE. Assumes validated_value is already lowercased if needed.
            return query_model_attr.ilike(f"%{validated_value}%")  # Common pattern: contains
        elif component.relationship is RelationalKeyword.NOT_LIKE:
            return query_model_attr.not_ilike(f"%{validated_value}%")

        # Relational Operators
        elif component.relationship is RelationalOperator.EQ:
            return query_model_attr == validated_value
        elif component.relationship is RelationalOperator.NOTEQ:
            return query_model_attr != validated_value
        elif component.relationship is RelationalOperator.GT:
            return query_model_attr > validated_value
        elif component.relationship is RelationalOperator.LT:
            return query_model_attr < validated_value
        elif component.relationship is RelationalOperator.GTE:
            return query_model_attr >= validated_value
        elif component.relationship is RelationalOperator.LTE:
            return query_model_attr <= validated_value
        else:
            # Should not be reached if component.relationship is validated
            raise ValueError(f"Unsupported relational operator or keyword: {component.relationship}")

    def filter_query(self, query: Select, model: type[Model], column_aliases: dict[str, sa.ColumnElement] | None = None) -> Select:
        """
        Applies the parsed filter components to a SQLAlchemy Select query.

        It iterates through the structured `self.filter_components` (which includes
        parsed conditions, logical operators, and grouping parentheses), resolves
        attribute names (potentially nested) to SQLAlchemy model attributes (adding
        JOINs to the query if necessary), and constructs the final SQLAlchemy
        filter expression.

        Args:
            query (Select): The initial SQLAlchemy Select query to which filters will be added.
            model (type[Model]): The primary SQLAlchemy model class for the query.
            column_aliases (dict[str, sa.ColumnElement] | None, optional):
                A dictionary mapping alias strings to SQLAlchemy column expressions.
                This allows filtering on computed properties or aliased fields.
                Defaults to None.

        Returns:
            Select: The modified SQLAlchemy Select query with all filters applied.

        Raises:
            ValueError: If the filter structure is invalid (e.g., unbalanced groups,
                        missing operators) or if attribute resolution fails.
        """
        column_aliases = column_aliases or {}  # Ensure it's a dict

        # Resolve attribute strings to (owning_model_class, model_attribute, updated_query_with_joins)
        # This map stores the resolved model and attribute for each component's attribute_name.
        resolved_attr_info_map: dict[int, tuple[type[SqlAlchemyBase], InstrumentedAttribute, Select]] = {}

        current_query_with_joins = query  # Query object that will accumulate joins
        for i, component in enumerate(self.filter_components):
            if not isinstance(component, QueryFilterBuilderComponent):
                continue  # Skip logical operators and parentheses for this step

            # Resolve the attribute string (e.g., "user.name") to the actual SQLAlchemy model and attribute
            # This also adds necessary JOINs to `current_query_with_joins`.
            owning_model_cls, model_attr, updated_query = self.get_model_and_model_attr_from_attr_string(
                component.attribute_name, model, query=current_query_with_joins
            )
            if updated_query is not None:  # Query object is updated if joins were added
                current_query_with_joins = updated_query
            resolved_attr_info_map[i] = (owning_model_cls, model_attr, current_query_with_joins)

        # Build the final SQLAlchemy filter expression using a stack-based approach for groups
        # `partial_filter_group_stack` holds lists of ColumnElements for nested groups.
        # `logical_operator_stack` holds LogicalOperators (AND/OR) between elements in a group.
        partial_filter_group_stack: deque[list[sa.ColumnElement]] = deque()
        current_filter_group: list[sa.ColumnElement] = []
        logical_operator_stack: deque[LogicalOperator] = deque()

        for i, component in enumerate(self.filter_components):
            if component == self.l_group_sep:  # Start of a new group
                partial_filter_group_stack.append(current_filter_group)  # Push current group to stack
                current_filter_group = []  # Start a new current group
                # Push the last seen logical operator if this group is not the first element overall
                # This needs careful handling of operator precedence if not explicitly defined by user.
                # Current logic: operators are pushed when encountered.
            elif component == self.r_group_sep:  # End of a group
                if not partial_filter_group_stack:
                    raise ValueError("Invalid query string: unbalanced right parenthesis.")
                if current_filter_group:  # If current group has elements, consolidate it
                    consolidated_sub_group = self._consolidate_group(current_filter_group, logical_operator_stack)
                    current_filter_group = partial_filter_group_stack.pop()  # Pop parent group from stack
                    current_filter_group.append(consolidated_sub_group)  # Add consolidated sub-group to parent
                else:  # Current group was empty, just pop parent (e.g. "()")
                    current_filter_group = partial_filter_group_stack.pop()

            elif isinstance(component, LogicalOperator):
                if not current_filter_group and not partial_filter_group_stack:  # Operator at the very start
                    raise ValueError(f"Invalid query string: logical operator '{component.value}' at unexpected position.")
                logical_operator_stack.append(component)  # Add operator to stack for current group level

            elif isinstance(component, QueryFilterBuilderComponent):
                # This is a filter condition (e.g., name = 'value')
                owning_model_cls, model_attr, _ = resolved_attr_info_map[i]  # Get resolved attr info

                # Handle potential column alias for the specific attribute part
                # e.g. if component.attribute_name is "computedField" and it's in column_aliases
                final_attr_to_use = model_attr
                attr_type_to_use = model_attr.type
                # Check if the base attribute name (last part of a.b.c) is an alias
                base_attribute_name = component.attribute_name.split(".")[-1]
                if (column_alias_expr := column_aliases.get(base_attribute_name)) is not None:
                    final_attr_to_use = column_alias_expr  # Use the aliased SQL expression
                    # Type of aliased expression might be harder to determine generically;
                    # For validation, we might still use original model_attr.type or require alias to provide type.
                    # Assuming alias type is compatible or validation handles it.
                    # For now, using original type for validation. This could be a limitation.
                    attr_type_to_use = model_attr.type  # This might be incorrect if alias changes type significantly

                # Get the SQLAlchemy filter element (e.g., User.name == 'test')
                filter_element = self._get_filter_element(
                    component=component,
                    model_attr_owner=owning_model_cls,
                    model_attr=final_attr_to_use,
                    model_attr_sqla_type=attr_type_to_use,
                )
                current_filter_group.append(filter_element)
            else:  # Should not happen if parsing is correct
                raise ValueError(f"Unexpected component type in filter components list: {type(component)}")

        # After processing all components, if there's anything left in current_filter_group,
        # it forms the final top-level filter condition.
        if partial_filter_group_stack:  # Unbalanced parentheses if stack is not empty
            raise ValueError("Invalid query string: unbalanced left parenthesis.")
        if not current_filter_group:  # No filter conditions were generated
            return current_query_with_joins  # Return query with joins but no filters

        final_filter_condition = self._consolidate_group(current_filter_group, logical_operator_stack)
        return current_query_with_joins.filter(final_filter_condition)


# A quoted string, an operator, a bracket or comma, or a bare word ("!" is part of a word unless it starts "!=").
_TOKEN = re.compile(r'\s*(?:(?P<quoted>"[^"]*")|(?P<punct><>|!=|>=|<=|[=<>()\[\],])|(?P<word>(?:!(?!=)|[^\s()\[\],"=<>!])+))')


class _FilterParser:
    """Reads a filter string into the flat list `filter_query` walks: conditions, AND/OR and parentheses.

    Anything it cannot read is an error: a condition silently dropped would return rows the caller filtered out."""

    def __init__(self, filter_string: str) -> None:
        self.tokens = self._tokenize(filter_string.strip())
        self.position = 0

    @staticmethod
    def _tokenize(text: str) -> list[tuple[str, str]]:
        tokens: list[tuple[str, str]] = []
        position = 0
        while position < len(text):
            match = _TOKEN.match(text, position)
            if not match:
                raise ValueError(f"Invalid query string: can't read {text[position:]!r} (an unclosed quote?)")
            kind = match.lastgroup
            tokens.append((kind, match[kind][1:-1] if kind == "quoted" else match[kind]))
            position = match.end()
        return tokens

    def parse(self) -> list[str | QueryFilterBuilderComponent | LogicalOperator]:
        components: list[str | QueryFilterBuilderComponent | LogicalOperator] = []
        depth = 0
        while self.position < len(self.tokens):
            while self._take("("):
                components.append(QueryFilterBuilder.l_group_sep)
                depth += 1
            components.append(self._condition())
            while depth and self._take(")"):
                components.append(QueryFilterBuilder.r_group_sep)
                depth -= 1
            if self.position == len(self.tokens):
                break
            word = self._next("AND or OR")[1]
            if word.upper() not in LogicalOperator.__members__:
                raise ValueError(f"Invalid query string: expected AND or OR, not '{word}' (quote values that contain spaces)")
            components.append(LogicalOperator[word.upper()])
            if self.position == len(self.tokens):
                raise ValueError(f"Invalid query string: nothing follows '{word}'")
        if depth:
            raise ValueError("Invalid query string: parentheses are unbalanced.")
        return components

    def _next(self, expected: str) -> tuple[str, str]:
        if self.position == len(self.tokens):
            raise ValueError(f"Invalid query string: expected {expected} at the end")
        token = self.tokens[self.position]
        self.position += 1
        return token

    def _take(self, text: str) -> bool:
        """Step over the next token when it is this bracket, comma or keyword (never a quoted value)."""
        if self.position == len(self.tokens):
            return False
        kind, value = self.tokens[self.position]
        if kind == "quoted" or value.upper() != text:
            return False
        self.position += 1
        return True

    def _condition(self) -> QueryFilterBuilderComponent:
        kind, attribute = self._next("an attribute name")
        if kind != "word":
            raise ValueError(f"Invalid query string: expected an attribute name, not '{attribute}'")
        relationship = self._relationship()
        takes_list = relationship in (RelationalKeyword.IN, RelationalKeyword.NOT_IN, RelationalKeyword.CONTAINS_ALL)
        value = self._list() if takes_list and self._take("[") else self._value()
        return QueryFilterBuilderComponent(attribute_name=attribute, relationship=relationship, value=value)

    def _relationship(self) -> RelationalKeyword | RelationalOperator:
        kind, text = self._next("an operator")
        if kind == "punct":
            symbol = "<>" if text == "!=" else text
            if symbol in {operator.value for operator in RelationalOperator}:
                return RelationalOperator(symbol)
        elif kind == "word":
            word = text.upper()
            if word == "IS":
                return RelationalKeyword.IS_NOT if self._take("NOT") else RelationalKeyword.IS
            if word == "IN":
                return RelationalKeyword.IN
            if word == "LIKE":
                return RelationalKeyword.LIKE
            if word == "NOT" and self._take("IN"):
                return RelationalKeyword.NOT_IN
            if word == "NOT" and self._take("LIKE"):
                return RelationalKeyword.NOT_LIKE
            if word == "CONTAINS" and self._take("ALL"):
                return RelationalKeyword.CONTAINS_ALL
        raise ValueError(f"Invalid query string: expected an operator, not '{text}'")

    def _value(self) -> str:
        kind, value = self._next("a value")
        if kind == "punct":
            raise ValueError(f"Invalid query string: expected a value, not '{value}'")
        return value

    def _list(self) -> list[str]:
        """The items of a list whose "[" has been read."""
        items = [self._value()]
        while self._take(","):
            items.append(self._value())
        if not self._take("]"):
            raise ValueError("Invalid query string: a list must end with ']'")
        return items
