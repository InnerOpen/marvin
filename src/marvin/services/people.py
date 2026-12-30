"""A `person` entry-type field holds a workspace member by their user id: a UUID as text. What counts as one, and the people a workspace offers."""

from typing import Any
from uuid import UUID


def person_id(value: Any) -> UUID | None:
    """The user id a value names, or None when it is not a UUID written as text."""
    if not isinstance(value, str):
        return None
    try:
        return UUID(value)
    except ValueError:
        return None


def person_problem(value: Any) -> str | None:
    """Why `value` is not a person (the member's user id, a UUID as text), or None when it is."""
    if not isinstance(value, str):
        return f"Expected a person (a member's user id as text), got {type(value).__name__}"
    if person_id(value) is None:
        return "A person is a member's user id (a UUID)"
    return None
