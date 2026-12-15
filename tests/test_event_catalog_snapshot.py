"""Characterization of the event catalog: what the registry says about every event type, and what the Events page
shows for it (`/api/event/types`, with each event's example webhook payload).

The snapshot (tests/data/event_catalog_snapshot.json) was taken before the catalog's metadata moved into the entries'
constructors, so it proves that move changed nothing: the same events, variables, scope/hidden/alias flags and sets.
An event whose example used to be the generic stub (no payload shape of its own) may now show an example derived from
its payload model; every other example is held exactly. After an intended catalog change, regenerate with
`MARVIN_WRITE_SNAPSHOT=1 pytest tests/test_event_catalog_snapshot.py` and read the diff.
"""

import json
import os
import pathlib
from dataclasses import asdict, fields

import pytest

from marvin.services.events import event_catalog as catalog
from marvin.services.events.event_catalog import CATALOG
from tests import _event_connections as evc

world = evc.world

SNAPSHOT = pathlib.Path(__file__).parent / "data" / "event_catalog_snapshot.json"

# The facts an entry has carried since before the registry; new fields (payload, example) are not part of the snapshot.
_FACTS = (
    "event_type",
    "name",
    "description",
    "category",
    "variables",
    "enabled",
    "audited",
    "audit_locked",
    "scope",
    "triggerable",
    "trigger_group",
    "emittable",
    "internal",
    "sent_by",
    "leads_to",
    "alias_of",
    "hidden",
)
_SETS = (
    "ALIASES",
    "HIDDEN_EVENT_TYPES",
    "PLATFORM_EVENT_TYPES",
    "TRIGGERABLE_EVENT_TYPES",
    "OPERATIONAL_EVENT_TYPES",
    "EMITTABLE_EVENT_TYPES",
    "INTERNAL_EVENT_TYPES",
    "_NO_EMITTER",
)


def _stub() -> dict:
    return {"documentType": "generic", "operation": "info", "workspaceId": "<workspace-uuid>"}


def _example(event_type: str) -> dict:
    from marvin.services.events.payload_schemas import get_payload_example

    return get_payload_example(event_type)


def _take(client) -> dict:
    listed = client.get("/api/event/types").json()
    entries = {}
    for e in CATALOG:
        row = asdict(e)
        assert {f.name for f in fields(e)} >= set(_FACTS)
        entries[e.event_type] = {k: row[k] for k in _FACTS}
        # Every entry opens with the common variables; only what follows them is kept in the snapshot.
        common = e.variables[: len(catalog.COMMON_VARS)] == catalog.COMMON_VARS
        entries[e.event_type]["common_variables"] = common
        if common:
            entries[e.event_type]["variables"] = row["variables"][len(catalog.COMMON_VARS) :]
    sets = {n: sorted(getattr(catalog, n)) if not isinstance(getattr(catalog, n), dict) else dict(sorted(getattr(catalog, n).items())) for n in _SETS}
    return {
        "entries": entries,
        "sets": sets,
        "trigger_groups": catalog.trigger_groups(),
        "listed": [{k: v for k, v in e.items() if k not in ("payloadExample", "variables")} for e in listed],
        "listed_variables_match": all(
            e["variables"]
            == [
                {"slug": v.slug, "description": v.description, "example": v.example, "type": v.type}
                for v in catalog.CATALOG_BY_TYPE[e["value"]].variables
            ]
            for e in listed
        ),
        "examples": {e.event_type: _example(e.event_type) for e in CATALOG},
        "listed_examples": {e["value"]: e["payloadExample"] for e in listed},
    }


def _saved() -> dict:
    return {json.loads(k): json.loads(v) for k, v in (line.split(": ", 1) for line in SNAPSHOT.read_text().splitlines())}


@pytest.fixture
def taken(world):
    return _take(evc._client(world))


def test_catalog_snapshot_is_current(taken):
    if os.environ.get("MARVIN_WRITE_SNAPSHOT"):
        SNAPSHOT.write_text("".join(f"{json.dumps(k)}: {json.dumps(v, separators=(',', ':'))}\n" for k, v in taken.items()))
    saved = _saved()
    assert taken["entries"] == saved["entries"]
    assert taken["sets"] == saved["sets"]
    assert taken["trigger_groups"] == saved["trigger_groups"]
    assert taken["listed"] == saved["listed"]
    assert taken["listed_variables_match"]


def test_example_payloads_only_change_where_they_were_the_generic_stub(taken):
    saved = _saved()["examples"]
    assert dict(taken["listed_examples"]) == {e: taken["examples"][e] for e in taken["listed_examples"]}
    assert set(taken["examples"]) == set(saved)
    changed = []
    for event_type, was in saved.items():
        now = taken["examples"][event_type]
        if now == was:
            continue
        assert was["documentData"] == _stub(), f"{event_type} had its own example and it changed"
        assert {k: v for k, v in now.items() if k != "documentData"} == {k: v for k, v in was.items() if k != "documentData"}
        changed.append(event_type)
    # Not a ceiling: a stub that is now derived can only get more specific.
    assert len(changed) <= sum(1 for was in saved.values() if was["documentData"] == _stub())
