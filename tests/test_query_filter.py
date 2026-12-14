"""`queryFilter`: every condition written is applied, or the request is refused."""

import uuid

import pytest

from marvin.db.models.groups import Groups
from marvin.schemas.response.query_filter import QueryFilterBuilder


def _read(text: str) -> str:
    return repr(QueryFilterBuilder(text))[len("<<QueryFilter: ") : -len(">>")]


@pytest.mark.parametrize(
    ("text", "parsed"),
    [
        ("name = a AND slug = b", "[name = a] AND [slug = b]"),
        ("name = a or slug = b", "[name = a] OR [slug = b]"),
        ("(name = a OR slug = b) AND x = 1", "( [name = a] OR [slug = b] ) AND [x = 1]"),
        ('name = "foo"', "[name = foo]"),
        ('name="two words"', "[name = two words]"),
        ('name LIKE "%a%"', "[name LIKE %a%]"),
        ('name = "a (b) AND c"', "[name = a (b) AND c]"),
        ("name IN [a,b]", "[name IN ['a', 'b']]"),
        ('name NOT IN [a, "b c"]', "[name NOT IN ['a', 'b c']]"),
        ("name != 3", "[name <> 3]"),
        ("deletedAt IS NOT NULL", "[deleted_at IS NOT None]"),
        ("createdAt >= 2026-01-01T10:00:00", "[created_at >= 2026-01-01T10:00:00]"),
    ],
)
def test_the_whole_filter_is_read(text, parsed):
    assert _read(text) == parsed


@pytest.mark.parametrize(
    "text",
    [
        "name",
        "name =",
        "name = a AND",
        "name = a slug = b",
        "name = two words",
        "(name = a",
        "name = a)",
        'name = "open',
        "name IN [a",
        "name IN a",
        "name LIKE [a]",
        "name CONTAINS ALL x",
    ],
)
def test_what_cannot_be_read_is_refused(text):
    with pytest.raises(ValueError):
        QueryFilterBuilder(text)


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("name = {a} AND slug = {b}", set()),
        ("name = {a} OR slug = {b}", {"a", "b"}),
        ('(name = "{a}" OR name = {b}) AND slug = {b}', {"b"}),
        ("name = {a} OR name = {b} AND slug = {a}", {"a"}),  # AND binds tighter than OR
        ("name IN [{a},{b}]", {"a", "b"}),
    ],
)
def test_the_filter_applies_to_the_query(db_session, text, found):
    import sqlalchemy as sa

    names = {"a": f"qf-a-{uuid.uuid4().hex[:8]}", "b": f"qf-b-{uuid.uuid4().hex[:8]}"}
    for name in names.values():
        db_session.add(Groups(session=db_session, name=name, slug=name))
    db_session.flush()
    try:
        query = QueryFilterBuilder(text.format(**names)).filter_query(sa.select(Groups), model=Groups)
        assert {g.name for g in db_session.scalars(query)} == {names[key] for key in found}
    finally:
        db_session.rollback()
