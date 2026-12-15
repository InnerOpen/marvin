"""DB-backed tests for ``?expand=full`` on the publishing list endpoints.

A site that needs asset roles or resources used to read every list item again through the
single-entry endpoint: one request per entry, ~470 for one site build. With ``expand=full`` the
collection read and the entries list return each entry in the single-read
shape. These pin that an expanded item IS the single read, that a page costs a fixed number of
queries whatever its size, that the plain response is untouched, and that expanding never shows
more than the single read would.
"""

import pytest
from fastapi.testclient import TestClient

from marvin.core.permissions import Permissions
from marvin.routes.publish import publishing_controller as pub
from marvin.schemas.publishing import PublishedEntryListItem
from tests import _publishing_expand
from tests._publishing_expand import SITE_TOKEN, count_queries

make_workspace = _publishing_expand.make_workspace
site = _publishing_expand.site


def _get(client: TestClient, path: str, **params):
    response = client.get(path, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def _single(client: TestClient, ws, slug: str) -> dict:
    return _get(client, f"/api/publish/{ws.group.slug}/entries/{slug}")


# ── an expanded item is the single read ─────────────────────────────────────────────────────────


def test_expanded_collection_items_equal_the_single_read(make_workspace, site):
    ws = make_workspace(3)
    client = site(ws)

    body = _get(client, f"/api/publish/{ws.group.slug}/collections/projects", expand="full")

    assert [e["slug"] for e in body["entries"]] == ws.slugs[::-1]  # by junction sort_order
    assert body["entryCount"] == 3
    for item in body["entries"]:
        single = _single(client, ws, item["slug"])
        assert single["order"] is None
        order = item.pop("order")
        single.pop("order")
        assert item == single
        assert isinstance(order, int)


def test_expanded_entries_list_items_equal_the_single_read(make_workspace, site):
    ws = make_workspace(3)
    client = site(ws)

    body = _get(client, f"/api/publish/{ws.group.slug}/entries", collection="projects", expand="full", limit=2, offset=1)

    assert body["meta"] == {"total": 3, "page": 1, "limit": 2, "offset": 1}
    assert [e["slug"] for e in body["data"]] == [ws.slugs[1], ws.slugs[0]]  # published_at desc, then paged
    for item in body["data"]:
        assert item == _single(client, ws, item["slug"])


def test_expanded_item_has_what_a_list_item_lacks(make_workspace, site):
    """The point of expanding: placements with roles, resources, every public membership, embeds."""
    ws = make_workspace(1)
    client = site(ws)

    (item,) = _get(client, f"/api/publish/{ws.group.slug}/collections/projects", expand="full")["entries"]

    assert "assetSlugs" not in item and "resourceSlugs" not in item and "featuredAsset" not in item
    assert [(a["role"], a["asset"]["slug"], a["asset"]["tags"]) for a in item["assets"]] == [
        ("hero", "hero-0", ["leather"]),
        ("gallery", "gallery-0", ["leather"]),
    ]
    assert [(r["role"], r["resource"]["slug"], r["resource"]["tags"]) for r in item["resources"]] == [
        ("primary-material", "waxed-canvas", ["leather"])
    ]
    assert [c["collection"]["slug"] for c in item["collections"]] == ["projects"]
    assert item["data"]["n"] == 0 and item["tags"] == ["leather"]
    assert "https://www.youtube.com/watch?v=dQw4w9WgXcQ" in item["embeds"]


# ── bounded queries ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("path", "params"),
    [
        ("collections/projects", {"expand": "full"}),
        ("entries", {"expand": "full", "limit": 100}),
        ("entries", {"collection": "projects", "expand": "full", "limit": 100}),
    ],
)
def test_expanded_page_costs_the_same_queries_at_any_size(make_workspace, site, path, params):
    """A fixed number of queries per page: 2 entries or 12, with their assets, resources, tags
    and embeds. A lazy load per entry or per attachment would scale with the page."""
    counts = []
    for n in (2, 12):
        ws = make_workspace(n)
        client = site(ws)
        with count_queries() as statements:
            body = _get(client, f"/api/publish/{ws.group.slug}/{path}", **params)
        entries = body["entries"] if isinstance(body, dict) and "entries" in body else body["data"] if isinstance(body, dict) else body
        assert len(entries) == n
        # Platform settings reads are left out: several services cache them per process for a few seconds, so whether a
        # request pays for one depends on what ran before it (and on the clock, under xdist) — not on the page size.
        counts.append(sum("FROM platform_settings" not in statement for statement in statements))

    assert counts[0] == counts[1], counts
    assert counts[1] <= 20, counts


def test_single_read_query_count_is_unchanged_by_attachments(make_workspace, site):
    ws = make_workspace(1)
    client = site(ws)

    with count_queries() as statements:
        _single(client, ws, ws.slugs[0])

    assert len(statements) <= 16, statements


# ── without expand: unchanged ───────────────────────────────────────────────────────────────────

LIST_ITEM_KEYS = set(PublishedEntryListItem(slug="s", title="t", entry_type="e", status="published").model_dump(by_alias=True))


def test_plain_responses_are_list_items(make_workspace, site):
    ws = make_workspace(2)
    client = site(ws)
    root = f"/api/publish/{ws.group.slug}"

    collection = _get(client, f"{root}/collections/projects")["entries"]
    entries = _get(client, f"{root}/entries", collection="projects")["data"]

    for items in (collection, entries):
        assert items
        for item in items:
            assert set(item) == LIST_ITEM_KEYS
            assert item["assetSlugs"] == [s for s in item["assetSlugs"] if not s.startswith("suggested")]
            assert sorted(item["assetSlugs"]) == sorted([f"hero-{item['data']['n']}", f"gallery-{item['data']['n']}"])
            assert item["resourceSlugs"] == ["waxed-canvas"]
            assert item["featuredAsset"]["slug"] == f"hero-{item['data']['n']}"
            assert "assets" not in item and "resources" not in item


def test_plain_collection_still_serves_drafts_to_a_read_all_token(make_workspace, site):
    """Unchanged: a ``read:all_entries`` token sees a collection's drafts in the plain list."""
    ws = make_workspace(1)
    client = site(ws, {**SITE_TOKEN, Permissions.READ_ALL_ENTRIES: True})

    plain = _get(client, f"/api/publish/{ws.group.slug}/collections/projects")

    assert ws.draft in [e["slug"] for e in plain["entries"]]


def test_unknown_expand_value_is_rejected(make_workspace, site):
    ws = make_workspace(1)
    client = site(ws)

    response = client.get(f"/api/publish/{ws.group.slug}/collections/projects", params={"expand": "everything"})

    assert response.status_code == 422


# ── visibility and permissions match the single read ────────────────────────────────────────────


def test_expanded_collection_serves_only_what_the_single_read_serves(make_workspace, site):
    """Drafts and non-publishable types are out — even for a ``read:all_entries`` token, since the
    single read 404s them — and so are private collections and AI-suggested assets."""
    ws = make_workspace(2)
    client = site(ws, {**SITE_TOKEN, Permissions.READ_ALL_ENTRIES: True})
    root = f"/api/publish/{ws.group.slug}"

    expanded = _get(client, f"{root}/collections/projects", expand="full")
    listed = _get(client, f"{root}/entries", expand="full", limit=100)

    for items in (expanded["entries"], listed["data"]):
        assert sorted(e["slug"] for e in items) == sorted(ws.slugs)
        for item in items:
            assert all(c["collection"]["slug"] != "hidden" for c in item["collections"])
            assert all(not a["asset"]["slug"].startswith("suggested") for a in item["assets"])
    assert expanded["entryCount"] == 2
    for hidden in (ws.draft, ws.inquiry):
        assert client.get(f"{root}/entries/{hidden}").status_code == 404


@pytest.mark.parametrize(
    ("path", "permission"),
    [("collections/projects", Permissions.READ_COLLECTIONS)],
)
def test_expanding_needs_the_single_read_permission(make_workspace, site, path, permission):
    ws = make_workspace(1)
    client = site(ws, {permission: True})
    url = f"/api/publish/{ws.group.slug}/{path}"

    assert client.get(url).status_code == 200
    assert client.get(url, params={"expand": "full"}).status_code == 403


def test_expanded_entries_list_needs_its_usual_permission(make_workspace, site):
    ws = make_workspace(1)
    client = site(ws, {Permissions.READ_COLLECTIONS: True})

    assert client.get(f"/api/publish/{ws.group.slug}/entries", params={"expand": "full"}).status_code == 403


def test_another_workspace_entries_never_appear(make_workspace, site):
    """A token is scoped to its own workspace: same collection slug elsewhere, none of its entries."""
    mine = make_workspace(1)
    theirs = make_workspace(2)
    client = site(mine)

    expanded = _get(client, f"/api/publish/{mine.group.slug}/collections/projects", expand="full")

    assert [e["slug"] for e in expanded["entries"]] == mine.slugs
    assert not set(theirs.slugs) & {e["slug"] for e in expanded["entries"]}


# ── the cap on unpaginated endpoints ────────────────────────────────────────────────────────────


def test_collection_past_the_cap_comes_back_unexpanded(make_workspace, site, monkeypatch):
    """Past ``PUBLISHING_MAX_EXPANDED_ENTRIES`` the response is the plain list, as from a server
    without ``expand``, so a client falls back to per-entry reads instead of failing."""
    monkeypatch.setattr(pub.settings, "PUBLISHING_MAX_EXPANDED_ENTRIES", 2)
    ws = make_workspace(3)
    client = site(ws)
    root = f"/api/publish/{ws.group.slug}"

    over = _get(client, f"{root}/collections/projects", expand="full")["entries"]

    assert len(over) == 3
    assert all("assetSlugs" in item and "assets" not in item for item in over)


def test_expanded_entries_page_keeps_the_page_size_cap(make_workspace, site):
    ws = make_workspace(1)
    client = site(ws)

    response = client.get(f"/api/publish/{ws.group.slug}/entries", params={"expand": "full", "limit": 101})

    assert response.status_code == 422
