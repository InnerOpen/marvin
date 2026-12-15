"""`marvin.core.coerce`: the conversions that used to be written out in each service, at the points their copies differed."""

import uuid
from datetime import UTC, datetime, timedelta, timezone

from marvin.core.coerce import as_aware, as_uuid, counted, naive_utc, plural, to_utc, uuids

NAIVE = datetime(2026, 1, 2, 3, 4, 5)  # noqa: DTZ001 - a naive time is the case under test
EASTERN = datetime(2026, 1, 1, 22, 4, 5, tzinfo=timezone(timedelta(hours=-5)))


def test_a_naive_time_is_utc():
    assert as_aware(NAIVE) == NAIVE.replace(tzinfo=UTC)
    assert to_utc(NAIVE) == NAIVE.replace(tzinfo=UTC)
    assert naive_utc(NAIVE) == NAIVE  # not read as the server's local time


def test_as_aware_keeps_the_zone_and_to_utc_converts_it():
    assert as_aware(EASTERN).utcoffset() == timedelta(hours=-5)
    assert to_utc(EASTERN).utcoffset() == timedelta(0) and to_utc(EASTERN) == EASTERN
    assert naive_utc(EASTERN) == NAIVE


def test_no_time_stays_none():
    assert as_aware(None) is None and to_utc(None) is None


def test_as_uuid_takes_a_uuid_or_its_text():
    value = uuid.uuid4()
    assert as_uuid(value) is value
    assert as_uuid(str(value)) == value and as_uuid(value.hex) == value
    for junk in (None, "", "nope", 0, 12, object()):
        assert as_uuid(junk) is None
    assert uuids([str(value), "nope", None, value]) == [value, value]


def test_plural_reads_as_english():
    words = {"entry": "entries", "day": "days", "asset": "assets", "box": "boxes", "match": "matches", "status": "statuses"}
    for one, many in words.items():
        assert plural(one, 2) == many and plural(one, 1) == one and plural(one, 0) == many
    assert counted(1, "entry") == "1 entry" and counted(5, "entry") == "5 entries"


def test_an_entry_link_id_may_have_spaces_round_it():
    from marvin.services.publish_entry_links import _as_id

    value = uuid.uuid4()
    assert _as_id(f"  {value}\n") == value and _as_id(value) is value and _as_id(12) is None
