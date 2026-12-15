"""The small conversions many services need: stored times as UTC, a UUID or None, and counted words.

Standard library only: the backup job imports it with no database or settings behind it.

Stored times are UTC whether or not they carry a timezone (SQLite hands them back naive), so a naive one is read as UTC.
"""

import uuid
from datetime import UTC, datetime


def as_aware(value: datetime | None) -> datetime | None:
    """`value` with a timezone: a naive one is UTC, an aware one is left in its own zone."""
    if value is None or value.tzinfo is not None:
        return value
    return value.replace(tzinfo=UTC)


def to_utc(value: datetime | None) -> datetime | None:
    """`value` as an aware time in UTC."""
    return None if value is None else as_aware(value).astimezone(UTC)


def naive_utc(value: datetime) -> datetime:
    """`value` as UTC without a timezone, the form the naive columns hold."""
    return to_utc(value).replace(tzinfo=None)


def as_uuid(value) -> uuid.UUID | None:
    """`value` (a UUID or its text) as a UUID, or None when it isn't one."""
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return None


def uuids(values) -> list[uuid.UUID]:
    """Those of `values` that are UUIDs, as UUIDs, in order."""
    return [found for found in map(as_uuid, values) if found is not None]


def plural(word: str, n: int) -> str:
    """`word` as it reads for `n` of them: "entry" → "entries", "box" → "boxes", "asset" → "assets"."""
    if n == 1:
        return word
    if word.endswith("y") and word[-2:-1] not in ("a", "e", "i", "o", "u"):
        return word[:-1] + "ies"
    if word.endswith(("s", "x", "ch", "sh")):
        return word + "es"
    return word + "s"


def counted(n: int, word: str) -> str:
    """ "1 entry", "3 entries"."""
    return f"{n} {plural(word, n)}"
