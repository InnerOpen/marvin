"""Tests for the `run_integration_action` scheduled-task handler.

The handler is the only core piece of the "poll a provider on a schedule" path: it loads entries
into a provider action's arguments, persists the returned records as entries (deduped by slug),
and writes back a rotated credential. Requires the SDK to build a fake provider, so it skips when
no integration package is installed.
"""

import uuid
from types import SimpleNamespace

import pytest
from marvin_integration_sdk import INTEGRATION_REGISTRY, IntegrationProvider
from pytest import fixture

from marvin.db.models.groups.groups import Groups
from marvin.db.models.groups.integrations import IntegrationModel
from marvin.db.models.platform.entries import Entries
from marvin.db.models.platform.entry_types import EntryTypes
from marvin.db.models.platform.event_log import EventLogModel
from marvin.services.scheduled_tasks.handlers import integrations as handler_mod
from marvin.services.scheduled_tasks.handlers.integrations import RunIntegrationActionHandler

RULES_TYPE = "ig-auto-reply"
LOG_TYPE = "ig-reply-log"


class _FakeProvider(IntegrationProvider):
    slug = "fake_ig"
    name = "Fake IG"

    def __init__(self):
        self.calls: list[tuple[str, dict, object]] = []
        self.result: dict = {}

    def run_action(self, key, args, ctx):
        self.calls.append((key, args, ctx))
        return self.result


class _RecordingSecrets:
    def __init__(self):
        self.written: list[tuple[str, str, object]] = []

    def get(self, slug, group_id=None):
        return "tok"

    def set(self, slug, value, group_id=None, session=None):
        self.written.append((slug, value, group_id))


@fixture
def provider(monkeypatch):
    p = _FakeProvider()
    monkeypatch.setitem(INTEGRATION_REGISTRY, p.slug, p)
    return p


@fixture
def secrets(monkeypatch):
    backend = _RecordingSecrets()
    monkeypatch.setattr("marvin.services.secrets.resolver.resolve_secret", lambda ref, gid=None: "tok")
    monkeypatch.setattr("marvin.services.secrets.factory.get_secret_backend", lambda: backend)
    monkeypatch.setattr("marvin.services.secrets.get_secret_backend", lambda: backend)
    return backend


@fixture
def workspace(db_session):
    gid = uuid.uuid4()
    marker = gid.hex[:8]
    g = Groups(session=db_session, name=f"ig-{marker}", slug=f"ig-{marker}")
    g.id = gid
    db_session.add(g)
    db_session.flush()
    rules_type = EntryTypes(
        session=db_session,
        group_id=gid,
        name="IG rule",
        slug=RULES_TYPE,
        schema_json={"fields": [{"key": "keywords", "label": "Keywords", "type": "text"}, {"key": "reply", "label": "Reply", "type": "textarea"}]},
    )
    log_type = EntryTypes(
        session=db_session,
        group_id=gid,
        name="IG reply log",
        slug=LOG_TYPE,
        schema_json={"fields": [{"key": "comment_id", "label": "Comment", "type": "text", "required": True}]},
    )
    db_session.add_all([rules_type, log_type])
    db_session.flush()
    db_session.add_all(
        [
            Entries(
                session=db_session,
                group_id=gid,
                entry_type_id=rules_type.id,
                title="Size rule",
                slug=f"size-{marker}",
                status="published",
                data_json={"keywords": "size, sizing", "reply": "S–XL"},
            ),
            Entries(
                session=db_session,
                group_id=gid,
                entry_type_id=rules_type.id,
                title="Draft rule",
                slug=f"draft-{marker}",
                status="draft",
                data_json={"keywords": "price", "reply": "not yet"},
            ),
            Entries(
                session=db_session,
                group_id=gid,
                entry_type_id=log_type.id,
                title="old reply",
                slug="ig-reply-c0",
                status="draft",
                data_json={"comment_id": "c0"},
            ),
        ]
    )
    db_session.add(
        IntegrationModel(
            session=db_session,
            group_id=gid,
            provider="fake_ig",
            name="IG",
            slug="ig",
            enabled=True,
            config={"ig_user_id": "1"},
            secret_ref="INTEGRATION_IG",
        )
    )
    db_session.commit()

    yield gid

    # entry_created (emitted when the handler persists records) writes an audit row per entry
    db_session.query(EventLogModel).filter(EventLogModel.workspace_id == gid).delete()
    db_session.query(Entries).filter(Entries.group_id == gid).delete()
    db_session.query(EntryTypes).filter(EntryTypes.group_id == gid).delete()
    db_session.query(IntegrationModel).filter(IntegrationModel.group_id == gid).delete()
    db_session.query(Groups).filter(Groups.id == gid).delete()
    db_session.commit()


TASK_CONFIG = {
    "integration": "ig",
    "action": "auto_reply",
    "args": {"dry_run": True, "max_age_days": 7},
    "inputs": {
        "rules": {"entry_type": RULES_TYPE, "status": "published", "as": "records"},
        "skip_comment_ids": {"entry_type": LOG_TYPE, "as": "field", "field": "comment_id"},
    },
    "outputs": {
        "records_entry_type": LOG_TYPE,
        "slug_prefix": "ig-reply-",
        "slug_field": "comment_id",
        "title_template": "Reply to @{username} ({keyword})",
        "status": "draft",
    },
}


def _run(gid, config=TASK_CONFIG, failure_count=0, schedule=None):
    task = SimpleNamespace(
        id=None,
        group_id=gid,
        task_config=config,
        failure_count=failure_count,
        schedule_type="interval" if schedule else None,
        schedule_config={"interval_seconds": schedule} if schedule else None,
    )
    return RunIntegrationActionHandler().execute(task, SimpleNamespace(dispatch=lambda **_: None))


def test_inputs_come_from_entry_data_json(db_session, workspace, provider, secrets):
    skipped = [{"comment_id": "c0", "reason": "already_replied"}]
    provider.result = {"checked": 4, "matched": 1, "sent": 0, "dry_run": True, "records": [], "skipped": skipped}

    summary = _run(workspace)

    key, args, ctx = provider.calls[0]
    assert key == "auto_reply"
    assert args["dry_run"] is True and args["max_age_days"] == 7
    assert [r["reply"] for r in args["rules"]] == ["S–XL"]  # only the published rule
    assert args["rules"][0]["keywords"] == "size, sizing" and "slug" in args["rules"][0]
    assert args["skip_comment_ids"] == ["c0"]
    assert ctx.secret == "tok" and ctx.config == {"ig_user_id": "1"}
    assert summary == "ig.auto_reply: checked=4 matched=1 sent=0 skipped=1 (dry run) → 0 log entries"


def test_rule_inputs_arrive_oldest_first_so_overlaps_resolve_the_same_way(db_session, workspace, provider, secrets):
    """A provider that takes the first matching rule must get a stable order, or a comment matching
    two rules gets a different reply on different runs."""
    from datetime import UTC, datetime, timedelta

    rules_type = db_session.query(EntryTypes).filter_by(group_id=workspace, slug=RULES_TYPE).one()
    now = datetime.now(UTC).replace(tzinfo=None)
    for name, age_days in (("younger", 1), ("older", 30)):
        entry = Entries(
            session=db_session,
            group_id=workspace,
            entry_type_id=rules_type.id,
            title=name,
            slug=f"rule-{name}",
            status="published",
            data_json={"keywords": "size", "reply": name},
        )
        db_session.add(entry)
        db_session.flush()
        entry.created_at = now - timedelta(days=age_days)
    db_session.commit()

    provider.result = {"checked": 0, "matched": 0, "sent": 0, "dry_run": True, "records": [], "skipped": []}
    _run(workspace)

    replies = [r["reply"] for r in provider.calls[0][1]["rules"]]
    assert replies.index("older") < replies.index("younger")


def test_a_routine_nothing_happened_run_is_not_worth_logging(db_session, workspace, provider, secrets):
    """A task polling every couple of minutes writes ~720 rows a day. Returning None keeps the idle
    runs out of the execution log so the runs that mattered stay findable."""
    provider.result = {"checked": 0, "matched": 0, "sent": 0, "dry_run": True, "records": [], "skipped": []}
    assert _run(workspace) is None

    # seeing comments but matching none is still nothing happening
    provider.result = {"checked": 42, "matched": 0, "sent": 0, "dry_run": True, "records": [], "skipped": [{"comment_id": "c", "reason": "no_match"}]}
    assert _run(workspace) is None


def test_a_run_that_did_something_always_reports(db_session, workspace, provider, secrets):
    for result in (
        {"checked": 2, "matched": 1, "sent": 0, "dry_run": True, "would_send": [{"comment_id": "c"}], "skipped": []},
        {"checked": 2, "matched": 1, "sent": 1, "dry_run": False, "records": [], "skipped": []},
        {"checked": 1, "matched": 1, "sent": 0, "skipped": [{"comment_id": "c", "reason": "send_failed: HTTP 400"}]},
        {"expires_in": 5183944, "secret_update": "new-tok"},
    ):
        provider.result = result
        assert _run(workspace) is not None, result


def test_records_become_entries_once(db_session, workspace, provider, secrets):
    record = {"comment_id": "c1", "media_id": "m1", "username": "fan", "keyword": "size", "reply": "S–XL", "text": "size?", "sent_at": "now"}
    provider.result = {"checked": 1, "matched": 1, "sent": 1, "dry_run": False, "records": [record], "skipped": []}

    first = _run(workspace)
    second = _run(workspace)

    assert first.endswith("→ 1 log entry")
    assert second.endswith("→ 0 log entries")
    rows = db_session.query(Entries).filter(Entries.group_id == workspace, Entries.slug == "ig-reply-c1").all()
    assert len(rows) == 1
    assert rows[0].title == "Reply to @fan (size)"
    assert rows[0].status == "draft"
    assert rows[0].data_json["comment_id"] == "c1"
    # the new log entry now feeds skip_comment_ids on the next run
    assert sorted(provider.calls[1][1]["skip_comment_ids"]) == ["c0", "c1"]


def test_secret_update_is_written_to_backend(db_session, workspace, provider, secrets):
    provider.result = {"expires_in": 5183944, "secret_update": "new-tok"}

    summary = _run(workspace, {"integration": "ig", "action": "refresh_token"})

    assert secrets.written == [("INTEGRATION_IG", "new-tok", workspace)]
    assert "credential rotated" in summary
    row = db_session.query(IntegrationModel).filter_by(group_id=workspace, slug="ig").first()
    db_session.refresh(row)
    assert row.secret_ref == "INTEGRATION_IG"


def test_guards_return_messages_instead_of_raising(db_session, workspace, provider, secrets, monkeypatch):
    assert "workspace" in _run(None)
    assert "not found" in _run(workspace, {**TASK_CONFIG, "integration": "ghost"})
    assert "needs 'integration'" in _run(workspace, {"action": "x"})

    row = db_session.query(IntegrationModel).filter_by(group_id=workspace, slug="ig").first()
    row.enabled = False
    db_session.commit()
    assert "disabled" in _run(workspace)
    row.enabled = True
    db_session.commit()

    monkeypatch.delitem(INTEGRATION_REGISTRY, "fake_ig")
    assert "not installed" in _run(workspace)
    assert provider.calls == []


def test_sdk_missing_short_circuits(monkeypatch, workspace):
    monkeypatch.setattr("marvin.services.integrations.INTEGRATIONS_AVAILABLE", False)
    assert "SDK not installed" in _run(workspace)


def test_provider_error_propagates_as_failure(db_session, workspace, provider, secrets):
    def boom(key, args, ctx):
        raise ValueError("Instagram API error: HTTP 401")

    provider.run_action = boom
    with pytest.raises(ValueError, match="HTTP 401"):
        _run(workspace)


def test_handler_is_registered_but_not_automation_allowed():
    from marvin.services.automation.actions.handler import AUTOMATION_ALLOWED_HANDLERS
    from marvin.services.scheduled_tasks import TaskHandlerRegistry

    assert TaskHandlerRegistry.is_registered("run_integration_action")
    assert "run_integration_action" not in AUTOMATION_ALLOWED_HANDLERS
    assert handler_mod.RunIntegrationActionHandler.config_schema["required"] == ["integration", "action"]


@pytest.mark.parametrize(("schedule", "alerts"), [(120, False), (30 * 24 * 3600, True), (None, True)], ids=["2-min poll", "monthly", "once"])
def test_a_network_blip_needs_attention_unless_the_next_run_is_soon(db_session, workspace, provider, secrets, monkeypatch, schedule, alerts):
    """A timeout fails the run (recorded as such). On a two-minute poll it isn't "needs attention" yet — the next run
    is minutes away (scheduled_tasks/blips.py); on a monthly or one-off task nothing retries it soon, so it is."""
    from marvin.services.integrations import errors

    calls = []
    monkeypatch.setattr(errors, "connection_failed", lambda *a, **k: calls.append(a))

    def slow(key, args, ctx):
        raise TimeoutError("The read operation timed out")

    provider.run_action = slow
    with pytest.raises(TimeoutError):
        _run(workspace, schedule=schedule)
    assert bool(calls) is alerts


def test_a_real_error_needs_attention_on_the_first_failure(db_session, workspace, provider, secrets, monkeypatch):
    from marvin.services.integrations import errors

    calls = []
    monkeypatch.setattr(errors, "connection_failed", lambda *a, **k: calls.append(a))

    def unauthorized(key, args, ctx):
        raise ValueError("Instagram API error: HTTP 401")

    provider.run_action = unauthorized
    with pytest.raises(ValueError):
        _run(workspace)
    assert len(calls) == 1


def test_a_notify_action_that_reports_sent_false_fails_the_run(db_session, workspace, provider, secrets, monkeypatch):
    """Apprise reports a refused message as data (`{"sent": False}`), not an error. A scheduled task must not record that as a
    success: the run fails (so the scheduler logs it) and the connection's error policy hears about it, as for an exception."""
    from marvin.services.integrations import errors
    from marvin.services.integrations.invoke import DeliveryRefusedError

    failed: list = []
    succeeded: list = []
    monkeypatch.setattr(errors, "connection_failed", lambda *a, **k: failed.append(a))
    monkeypatch.setattr(errors, "connection_succeeded", lambda *a, **k: succeeded.append(a))
    provider.actions = (SimpleNamespace(key="auto_reply", requires_approval=False, capability="notify"),)
    provider.result = {"sent": False, "targets": 1}

    with pytest.raises(DeliveryRefusedError, match="did not deliver"):
        _run(workspace)
    assert len(failed) == 1 and succeeded == []

    provider.result = {"sent": True, "targets": 1}  # delivered: an ordinary run
    _run(workspace)
    assert len(failed) == 1 and len(succeeded) == 1


def test_sent_false_on_a_non_notify_action_is_not_a_failed_run(db_session, workspace, provider, secrets, monkeypatch):
    from marvin.services.integrations import errors

    failed: list = []
    monkeypatch.setattr(errors, "connection_failed", lambda *a, **k: failed.append(a))
    provider.result = {"sent": False, "dry_run": True}
    _run(workspace)
    assert failed == []


def test_an_action_that_needs_approval_is_not_run_by_a_schedule(db_session, workspace, provider, secrets):
    provider.actions = (SimpleNamespace(key="auto_reply", requires_approval=True, capability=None),)

    assert _run(workspace).startswith("Skipped: 'auto_reply' needs a person's approval")
    assert provider.calls == []


def test_a_secret_named_in_the_arguments_is_resolved_and_kept_out_of_errors(db_session, workspace, provider, secrets, monkeypatch):
    monkeypatch.setattr("marvin.services.secrets.resolver.resolve_secret", lambda ref, gid=None: f"value-of-{ref}")
    config = {"integration": "ig", "action": "refresh_token", "args": {"signing": "{{SIGNING}}"}}

    _run(workspace, config)
    assert provider.calls[0][1] == {"signing": "value-of-SIGNING"}

    def echo(key, args, ctx):
        raise ValueError(f"bad key {args['signing']}")

    provider.run_action = echo
    with pytest.raises(Exception) as failure:
        _run(workspace, config)
    assert "value-of-SIGNING" not in str(failure.value) and "bad key" in str(failure.value)
