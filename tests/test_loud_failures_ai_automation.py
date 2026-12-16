"""A failure in AI and automation services is loud and truthful (audit sweep B2).

Gates that cannot decide fail closed with a logged reason; lookups that fail say so and are not cached as good;
helpers that returned an empty value now log why. Each test makes the dependency raise and asserts the log and the result.
"""

import json
import logging
import uuid
from types import SimpleNamespace

import pytest

from marvin.services.ai.agent import AgentTool, _approval_needed
from marvin.services.ai.tools import bulk_writes
from tests import _tool_gateway

workspace = _tool_gateway.workspace


@pytest.fixture
def logs(caplog):
    """Records from every `marvin` logger, whatever the app's own logging config does to propagation."""
    root = logging.getLogger("marvin")
    root.addHandler(caplog.handler)
    caplog.set_level(logging.DEBUG)
    yield caplog
    root.removeHandler(caplog.handler)


def _warned(logs, text: str) -> bool:
    return any(r.levelno >= logging.WARNING and text in r.getMessage() for r in logs.records)


# ── S12-03 / S13-01: an approval gate that cannot decide asks first ──────────


def _boom(ctx, args):
    raise RuntimeError("db went away")


def _spec(calls, **gates):
    return SimpleNamespace(name="trash_entries", handler=lambda ctx, args: calls.append(args) or json.dumps({"ok": True}), bulk_write=None, **gates)


@pytest.mark.parametrize("gate", ["bulk_write", "ask_first"])
def test_a_gate_that_raises_pends_the_call_on_a_run_that_can_park(gate, logs):
    calls: list = []
    spec = _spec(calls)
    setattr(spec, gate, _boom)
    run, check = bulk_writes.bind(spec, ctx=None, can_park=True)
    preview = check({"x": 1})
    assert preview is not None and preview["action"] == "check_failed" and "could not check" in preview["summary"]
    assert calls == []  # the handler runs only once approved
    assert _warned(logs, "approval check for trash_entries failed")


@pytest.mark.parametrize("gate", ["bulk_write", "ask_first"])
def test_a_gate_that_raises_refuses_the_call_where_nothing_can_park(gate, logs):
    calls: list = []
    spec = _spec(calls)
    setattr(spec, gate, _boom)
    out = json.loads(bulk_writes.unattended(spec, None)({"x": 1}))
    assert "could not check" in out["error"] and calls == []
    assert _warned(logs, "approval check for trash_entries failed")


def test_the_loop_pends_a_call_whose_check_raises(logs):
    def check(args):
        raise RuntimeError("boom")

    tool = AgentTool(name="trash_entries", description="", input_schema={}, run=lambda a: "{}", approval_check=check)
    pend, preview = _approval_needed(tool, {})
    assert pend is True and preview["action"] == "check_failed"
    assert _warned(logs, "approval check for trash_entries raised")


# ── S12-05: a failed price read is not cached as an empty table ──────────────


@pytest.mark.parametrize("module", ["price_feed", "price_overrides"])
def test_a_failed_price_read_keeps_the_last_good_table_and_retries(module, monkeypatch, logs):
    import importlib

    from marvin.db import db_setup

    mod = importlib.import_module(f"marvin.services.ai.{module}")
    fn = mod._table if module == "price_feed" else mod.overrides
    good = {"openai": {"gpt-x": object()}}

    def broken():
        raise RuntimeError("database is locked")

    monkeypatch.setattr(db_setup, "session_context", broken)
    monkeypatch.setattr(mod, "_cache", None)
    monkeypatch.setattr(mod, "_cache_at", 0.0)

    assert fn() == {}
    assert mod._cache is None  # the failure was not stored as if it were the table
    assert _warned(logs, "could not read the price")

    monkeypatch.setattr(mod, "_cache", good)  # a stale table (past CACHE_SECONDS) survives a later failure
    monkeypatch.setattr(mod, "_cache_at", -10_000.0)
    assert fn() is good
    assert mod._cache_at == -10_000.0  # still stale: the next call looks again


# ── S12-15: silent degradations say so ───────────────────────────────────────


def test_an_unreadable_asset_image_is_logged(monkeypatch, logs):
    from marvin.services.ai import context as ctx_mod
    from marvin.services.storage import provider_factory

    monkeypatch.setattr(provider_factory, "provider_for", lambda name: (_ for _ in ()).throw(RuntimeError("no storage")))
    builder = ctx_mod.ContextBuilder(session=None, group_id=uuid.uuid4())
    builder._ctx.assets = [{"id": "a1", "mime_type": "image/png", "storage_key": "k", "storage_provider": "local"}]
    builder.with_asset_images()
    assert "image_data" not in builder._ctx.assets[0]
    assert _warned(logs, "could not read image asset a1")


def test_a_failed_embedding_is_logged(logs):
    from marvin.services.ai import context as ctx_mod

    class Provider:
        def embed(self, texts, model):
            raise RuntimeError("quota")

    builder = ctx_mod.ContextBuilder(session=None, group_id=uuid.uuid4())
    builder.with_semantic_search("q", Provider(), "m")
    assert _warned(logs, "embedding the query failed")


def test_an_integrations_lookup_failure_is_logged_at_warning(monkeypatch, logs):
    import marvin.services.integrations as integrations
    from marvin.services.ai.media import capability

    monkeypatch.setattr(integrations, "integrations_providing", _boom_two)
    assert capability._integrations_providing("image.crop", uuid.uuid4()) == []
    assert _warned(logs, "integrations_providing(image.crop) failed")


def _boom_two(*args, **kwargs):
    raise RuntimeError("lookup")


# ── S13-09: a provider that cannot be set up is not "no provider" ────────────


def test_a_provider_setup_failure_is_logged_and_returned_for_ai_tools(workspace, db_session, monkeypatch):
    from dataclasses import replace

    from marvin.db.models.users.roles import WorkspaceRole
    from marvin.services.ai import factory
    from marvin.services.ai.tool_gateway import invoke_unattended
    from marvin.services.ai.tools import TOOL_REGISTRY
    from tests._tool_gateway import _echo, _user

    def broken(session, group_id):
        raise RuntimeError("secret did not resolve")

    monkeypatch.setattr(factory, "get_workspace_ai_provider", broken)
    for name in ("search_content", "find_entries"):
        monkeypatch.setitem(TOOL_REGISTRY, name, replace(TOOL_REGISTRY[name], handler=_echo))
    seen = SimpleNamespace(calls=[])
    log = SimpleNamespace(
        warning=lambda *a, **k: seen.calls.append(("warning", a)),
        exception=lambda *a, **k: seen.calls.append(("exception", a)),
        info=lambda *a, **k: None,
    )
    user = _user(workspace, WorkspaceRole.OWNER)

    ai = invoke_unattended(db_session, workspace.gid, user, "search_content", {}, source="mcp", logger=log)
    assert "AI provider could not be set up" in ai["error"]
    assert any(kind == "exception" and "search_content" in a[1] for kind, a in seen.calls)

    read = invoke_unattended(db_session, workspace.gid, user, "find_entries", {}, source="mcp", logger=log)
    assert read["ran"] is True and read["provider"] is False  # read tools still work without a provider


# ── S13-11 / S14-12: helpers that returned an empty value now log why ───────


def test_event_data_logs_when_the_payload_cannot_be_read(logs):
    from marvin.services.alerting import event_data

    class Doc:
        def model_dump(self, mode):
            raise RuntimeError("bad model")

    assert event_data(SimpleNamespace(document_data=Doc(), event_type="x")) == {}
    assert _warned(logs, "payload could not be read")


def test_post_preview_logs_when_it_cannot_be_built(monkeypatch, logs):
    from marvin.services.automation import approvals

    monkeypatch.setattr(approvals, "_post_preview", _boom_two)
    assert approvals.post_preview(None, SimpleNamespace(id="r1")) is None
    assert _warned(logs, "could not build the post preview")


def test_image_dimension_failure_is_logged(tmp_path, logs):
    from marvin.services.assets.metadata_extractor import AssetMetadataExtractor

    bad = tmp_path / "broken.png"
    bad.write_bytes(b"not an image")
    assert AssetMetadataExtractor()._extract_image_metadata(bad) == (None, None, None)
    assert _warned(logs, "could not read the image dimensions")


def test_asset_public_url_failure_is_logged_and_falls_back(monkeypatch, logs):
    from marvin.services.ai.tools.builtins import _asset_public_url
    from marvin.services.storage import provider_factory

    monkeypatch.setattr(provider_factory, "asset_public_url", lambda asset: (_ for _ in ()).throw(RuntimeError("no storage")))
    asset = SimpleNamespace(id="a1", storage_key="k", public_url="/stored")
    assert _asset_public_url(asset) == "/stored"
    assert _warned(logs, "could not build the public URL of asset a1")


def test_run_context_logs_a_featured_image_url_failure(monkeypatch, logs):
    from marvin.services.automation import run_context
    from marvin.services.storage import provider_factory

    monkeypatch.setattr(provider_factory, "asset_public_url", lambda asset: (_ for _ in ()).throw(RuntimeError("no storage")))
    asset = SimpleNamespace(mime_type="image/png", pending_suggestion=False)
    link = SimpleNamespace(asset=asset, role="hero", position=0, metadata_json={})
    entry = SimpleNamespace(id="e1", entry_assets=[link])
    assert run_context._featured_image_url(entry) is None
    assert _warned(logs, "could not build its featured image URL")


def test_a_failed_turn_release_is_logged(logs):
    from marvin.services.automation import entry_turn

    class Session:
        rolled_back = 0

        def query(self, *a, **k):
            raise RuntimeError("db gone")

        def rollback(self):
            self.rolled_back += 1

    session = Session()
    automation = SimpleNamespace(id=uuid.uuid4(), slug="wf")
    original = entry_turn._take_turn
    entry_turn._take_turn = lambda *a, **k: True
    try:
        with entry_turn._entry_turn(session, automation, uuid.uuid4()):
            pass
    finally:
        entry_turn._take_turn = original
    assert session.rolled_back == 1
    assert _warned(logs, "couldn't give back its turn")


# ── S14-06: idempotency bookkeeping failures are logged, and the update retried once ──


def _gate(session):
    from marvin.services.automation import idempotency

    gate = object.__new__(idempotency.Gate)
    gate.session, gate.hours, gate.row_id = session, 24, uuid.uuid4()
    gate._hash, gate._slug = "hash123", "wf"
    return gate


class _FlakySession:
    def __init__(self, fail_times: int):
        self.fail_times, self.commits, self.rollbacks = fail_times, 0, 0

    def execute(self, stmt):
        if self.fail_times:
            self.fail_times -= 1
            raise RuntimeError("database is locked")

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def query(self, *a, **k):
        raise RuntimeError("database is locked")


def test_complete_retries_once_before_giving_up(logs):
    session = _FlakySession(fail_times=1)
    _gate(session).complete({"ok": True})
    assert session.commits == 1 and session.rollbacks == 1
    assert not _warned(logs, "could not be completed")


def test_complete_logs_when_the_record_cannot_be_written(logs):
    session = _FlakySession(fail_times=2)
    _gate(session).complete({"ok": True})
    assert session.commits == 0 and session.rollbacks == 2
    assert _warned(logs, "could not be completed (workflow wf, key hash hash123)")


def test_release_logs_when_the_claim_cannot_be_given_back(logs):
    session = _FlakySession(fail_times=0)
    _gate(session).release()
    assert session.rollbacks == 1
    assert _warned(logs, "could not release the claim after a failed call (workflow wf, key hash hash123)")


# ── S16-01: the paid-step guard ───────────────────────────────────────────────


def test_guards_paid_counts_doubt_as_paid_and_says_why(monkeypatch, logs):
    from marvin.services.integrations import estimate

    monkeypatch.setattr(estimate, "paid_call", _boom_paid)
    actions = [{"kind": "approval"}, {"kind": "integration", "integration": "studio", "action": "x"}]
    assert estimate.guards_paid(None, uuid.uuid4(), actions, 0, {}) is True
    assert _warned(logs, "counting it as paid")


def _boom_paid(*a, **k):
    raise RuntimeError("bug in the check")


def test_an_uninstalled_provider_skips_its_step_not_the_whole_check(monkeypatch, logs):
    from marvin.services import integrations
    from marvin.services.integrations import estimate

    rows = {"gone": SimpleNamespace(enabled=True, provider="removed-plugin"), "paid": SimpleNamespace(enabled=True, provider="p")}

    class Query:
        def __init__(self, session):
            self.session = session

        def filter_by(self, **kw):
            self.slug = kw["slug"]
            return self

        def first(self):
            return rows[self.slug]

    session = SimpleNamespace(query=lambda model: Query(session))

    def get_provider(name):
        if name == "removed-plugin":
            raise KeyError(name)
        return SimpleNamespace(name="P")

    monkeypatch.setattr(integrations, "get_provider", get_provider)
    from marvin.services.automation.actions import integration as action_mod

    paid_action = SimpleNamespace(cost_hint="paid")
    monkeypatch.setattr(action_mod, "_declared_action", lambda provider, key: paid_action)

    gone = {"kind": "integration", "integration": "gone", "action": "x"}
    paid = {"kind": "integration", "integration": "paid", "action": "x"}
    assert estimate.paid_call(session, uuid.uuid4(), gone, {}) is None
    assert _warned(logs, "provider removed-plugin is not installed")
    actions = [{"kind": "approval"}, gone, paid]
    assert estimate.guards_paid(session, uuid.uuid4(), actions, 0, {}) is True  # the step after the gone one still counts


def test_approval_estimate_logs_when_it_fails(monkeypatch, logs):
    from marvin.services.integrations import estimate

    monkeypatch.setattr(estimate, "_approval_estimate", _boom_two)
    assert estimate.approval_estimate(None, SimpleNamespace(id="r1")) is None
    assert _warned(logs, "could not estimate the cost")
