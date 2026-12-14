from sqlalchemy.exc import IntegrityError


class MissingClaimException(Exception):
    """Exception raised when a required claim is missing."""

    ...


def registered_exceptions() -> dict:
    """Returns a dictionary of registered exceptions and their default messages."""
    return {
        IntegrityError: "Database integrity error",
        MissingClaimException: "Required authentication claim is missing",
    }
