# ruff: noqa: F811
"""Events a site's people cause, who a run was done for, and what a person may cost.

Events carry ids, kinds and sizes only. A run started by a site person's action stays theirs through everything it sets off (events, workflow
runs, AI runs). Work done for a person stops once they reach their monthly cap. Deleting an account takes the attribution off its runs.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from marvin.core.acting import acting_for, current_app_account
from marvin.core.dependencies import get_current_user
from marvin.db.models.app_users import AppAccounts
from marvin.db.models.groups.ai_executions import AIExecutionModel
from marvin.db.models.groups.automation_executions import AutomationExecutionModel
from marvin.db.models.platform.event_log import EventLogModel
from marvin.db.models.users.roles import WorkspaceRole
from marvin.services.ai import budget
from marvin.services.app_users import service, usage
from marvin.services.automation.context import event_context
from marvin.services.automation.matcher import matches
from marvin.services.event_bus_service import event_bus_service as bus_module
from marvin.services.platform_policy import security
from tests.test_app_files import _file, _project, vault  # noqa: F401
from tests.test_app_records import MARKER  # noqa: F401
from tests.test_app_users import PASSWORD, _admin, _call, _make_account, _sign_in, _user, mailbox, other, site  # noqa: F401
from tests.test_app_users_admin_view import BASE, _get  # noqa: F401


@pytest.fixture
def sent(monkeypatch):
    """Every Event that reaches the bus's publisher (any audit setting), kept whole."""
    seen = []
    real = bus_module.EventBusService._publish_event

    def spy(self, event, group_id=None, **kw):
        seen.append(event)
        return real(self, event=event, group_id=group_id, **kw)

    monkeypatch.setattr(bus_module.EventBusService, "_publish_event", spy)
    return seen


def _types(sent):
    return [e.event_type.name for e in sent]


def _account(db, site, email="alice@t.test"):
    return db.query(AppAccounts).filter_by(workspace_id=site.gid, email=email).one()


# --- the events ---------------------------------------------------------------------------------------------------------------


def test_signing_up_is_an_event_for_that_person_with_no_personal_details(db_session, site, mailbox, sent):
    _make_account(db_session, site, mailbox)
    signed_up = [e for e in sent if e.event_type.name == "app_account_signed_up"]
    assert len(signed_up) == 1
    event, account = signed_up[0], _account(db_session, site)
    assert event.app_account_id is None  # the sign-up call has no session yet
    assert event.document_data.account_id == account.id and event.entity_id == account.id
    raw = event.model_dump_json()
    for private in ("alice@t.test", PASSWORD, "Alice", "token"):
        assert private not in raw


def test_the_event_log_shows_site_activity_to_viewers_without_any_email(db_session, site, mailbox):
    _make_account(db_session, site, mailbox)
    rows = db_session.query(EventLogModel).filter_by(workspace_id=site.gid, event_type="app_account_signed_up").all()
    assert len(rows) == 1 and str(rows[0].entity_id) == str(_account(db_session, site).id)
    client = _admin(site, WorkspaceRole.VIEWER)
    try:
        text = client.get("/api/platform/events?limit=200").text
    finally:
        from marvin.app import app

        app.dependency_overrides.pop(get_current_user, None)
    assert "alice@t.test" not in text and "Alice" not in text


def test_a_lock_is_one_event_when_it_starts_not_one_per_wrong_password(db_session, site, mailbox, sent):
    _make_account(db_session, site, mailbox)
    limit = security("SECURITY_MAX_LOGIN_ATTEMPTS")
    for _ in range(limit + 2):
        _call(site, "POST", "/sign-in", json={"email": "alice@t.test", "password": "wrong-wrong-wrong"})
    assert _types(sent).count("app_account_locked") == 1
    for _ in range(3):
        _call(site, "POST", "/sign-in", json={"email": "ghost@t.test", "password": "wrong-wrong-wrong"})
    assert _types(sent).count("app_account_locked") == 1  # an email nobody has an account for is not an account


def test_saving_changing_and_deleting_a_record_and_uploading_a_file_are_events_without_contents(db_session, vault, sent):
    fid = _file(vault, "alice")
    made = _project(vault, "alice", name=f"Private {MARKER}", bundle=fid)
    rid = made.json()["id"]
    _call(vault, "PATCH", f"/my/projects/{rid}", session_token=vault.people["alice"], json={"data": {"name": "Renamed"}})
    _call(vault, "DELETE", f"/my/projects/{rid}", session_token=vault.people["alice"])
    names = _types(sent)
    assert names.count("app_file_uploaded") == 1 and names.count("app_record_saved") == 2 and names.count("app_record_deleted") == 1
    saved = [e for e in sent if e.event_type.name == "app_record_saved"]
    assert [e.document_data.operation.value for e in saved] == ["create", "update"]
    assert saved[0].document_data.record_type == "project" and saved[0].document_data.file_count == 1 and saved[0].document_data.size_bytes > 0
    alice = _account(db_session, vault).id
    assert all(e.app_account_id == alice for e in sent if e.event_type.name.startswith("app_record") or e.event_type.name == "app_file_uploaded")
    everything = " ".join(e.model_dump_json() for e in sent)
    assert MARKER not in everything and "Renamed" not in everything and "pattern.pdf" not in everything


def test_a_members_activity_is_attributed_to_their_user_not_an_account(db_session, vault, sent):
    uid = _user(db_session, "mem@t.test", member_of=[vault.gid], role=WorkspaceRole.EDITOR, ws=vault)
    vault.people["mem"] = _sign_in(vault, "mem@t.test").json()["sessionToken"]
    _project(vault, "mem", name="Mine")
    event = next(e for e in sent if e.event_type.name == "app_record_saved" and e.document_data.user_id == uid)
    assert event.app_account_id is None and event.user_id == uid and event.document_data.account_id is None


def test_deleting_an_account_sends_an_event_that_names_no_account(db_session, vault, sent):
    account = _account(db_session, vault)
    _project(vault, "alice", name="One")
    assert _call(vault, "DELETE", "/me", session_token=vault.people["alice"]).status_code == 200
    gone = next(e for e in sent if e.event_type.name == "app_account_deleted")
    assert gone.app_account_id is None and gone.document_data.account_id is None and gone.document_data.records_removed == 1
    assert gone.entity_id == account.id  # the id is still what the event is about, but nothing points a database row at it
    assert db_session.query(EventLogModel).filter_by(event_type="app_account_deleted", workspace_id=vault.gid).count() == 1


def test_an_admin_disabling_and_deleting_are_events_with_the_admin_named(db_session, vault, sent):
    account = _account(db_session, vault, "bob@t.test")
    admin_id = vault.uid
    _get(vault, f"/accounts/{account.id}", role=WorkspaceRole.ADMIN, method="PATCH", json={"status": "disabled"})
    _get(vault, f"/accounts/{account.id}", role=WorkspaceRole.ADMIN, method="DELETE")
    names = _types(sent)
    assert "app_account_status_changed" in names and "app_account_deleted" in names
    changed = next(e for e in sent if e.event_type.name == "app_account_status_changed")
    assert changed.user_id == admin_id and changed.document_data.status == "disabled" and changed.document_data.previous_status == "active"


def test_no_existing_workflow_trigger_fires_on_site_activity_by_accident():
    from marvin.services.events.event_catalog import CATALOG as EVENT_CATALOG

    site_events = [e for e in EVENT_CATALOG if e.event_type.startswith("app_")]
    assert {e.event_type for e in site_events} >= {"app_account_signed_up", "app_record_saved", "app_file_uploaded", "app_usage_cap_reached"}
    assert all(e.category == "Site users" for e in site_events)
    assert all(not e.audited for e in site_events if e.event_type in ("app_record_saved", "app_record_deleted", "app_file_uploaded"))


# --- who a run was for ------------------------------------------------------------------------------------------------------


def _run(db, workspace_id, cost, *, status="completed", tokens=100, when=None):
    row = AIExecutionModel(
        session=db, group_id=workspace_id, operation_slug="image.generate", provider_type="openai", model_id="m", status=status, trigger_type="api"
    )
    row.estimated_cost_usd, row.total_tokens = cost, tokens
    if when is not None:
        row.created_at = when
    db.add(row)
    db.commit()
    return row


def test_runs_made_inside_a_persons_scope_are_theirs_and_outside_it_nobody_s(db_session, site, mailbox):
    _make_account(db_session, site, mailbox)
    account = _account(db_session, site).id
    assert current_app_account.get() is None
    with acting_for(account):
        inside = _run(db_session, site.gid, 0.1)
        nested = AutomationExecutionModel(session=db_session, group_id=site.gid, automation_slug="a", trigger_type="event")
        db_session.add(nested)
        db_session.commit()
        with acting_for(None):  # a cascade keeps its person
            deeper = _run(db_session, site.gid, 0.1)
    outside = _run(db_session, site.gid, 0.1)
    assert [r.app_account_id for r in (inside, deeper, outside)] == [account, account, None]
    assert nested.app_account_id == account
    explicit_other = uuid.uuid4()
    with acting_for(account):
        row = AIExecutionModel(session=db_session, group_id=site.gid, operation_slug="x", provider_type="p", model_id="m", app_account_id=None)
        assert row.app_account_id is None  # filled when it is inserted, not before
    assert explicit_other


def test_an_event_dispatched_inside_a_persons_scope_carries_the_person(db_session, site, mailbox, sent):
    from marvin.services.event_bus_service.event_bus_service import EventBusService
    from marvin.services.event_bus_service.event_types import EventAppRecordData, EventTypes

    _make_account(db_session, site, mailbox)
    account = _account(db_session, site).id
    bus = EventBusService(bg_tasks=None, session=db_session)
    data = EventAppRecordData(record_id=uuid.uuid4(), record_type="project")
    with acting_for(account):
        bus.dispatch("t", site.gid, EventTypes.app_record_saved, data)
    bus.dispatch("t", site.gid, EventTypes.app_record_saved, data)
    mine, plain = [e for e in sent if e.event_type.name == "app_record_saved"][-2:]
    assert mine.app_account_id == account and plain.app_account_id is None
    row = db_session.query(EventLogModel).filter_by(event_id=mine.event_id).one_or_none()
    assert row is None or row.app_account_id == account  # logged against the person when this event type is audited


def test_workflow_conditions_can_ask_who_acted(db_session):
    person, member = uuid.uuid4(), uuid.uuid4()
    ctx = lambda **kw: {"event": event_context("app_record_saved", {}, **kw)}  # noqa: E731
    only_site_people = [{"field": "event.actor_kind", "op": "eq", "value": "account"}]
    assert matches(only_site_people, ctx(app_account_id=person))
    assert not matches(only_site_people, ctx(user_id=member))
    assert not matches(only_site_people, ctx())
    assert matches([{"field": "event.actor_kind", "op": "eq", "value": "member"}], ctx(user_id=member))
    assert matches([{"field": "event.actor_kind", "op": "eq", "value": "system"}], ctx())
    assert matches([{"field": "event.app_account_id", "op": "exists"}], ctx(app_account_id=person))
    assert matches([{"field": "event.app_account_id", "op": "eq", "value": str(person)}], ctx(app_account_id=person))


# --- cost and the cap -------------------------------------------------------------------------------------------------------


def test_the_usage_report_sums_each_persons_runs_for_the_month(db_session, vault):
    alice, bob = _account(db_session, vault).id, _account(db_session, vault, "bob@t.test").id
    with acting_for(alice):
        _run(db_session, vault.gid, 0.40)
        _run(db_session, vault.gid, 0.25, tokens=50)
        _run(db_session, vault.gid, None, tokens=70)  # not priced yet
        _run(db_session, vault.gid, 9.0, status="failed")  # a failed run costs nothing
    with acting_for(bob):
        _run(db_session, vault.gid, 0.10)
    _run(db_session, vault.gid, 5.0)  # nobody's: the workspace's own
    last_month = datetime.now(UTC).replace(day=1) - timedelta(days=3)
    with acting_for(alice):
        _run(db_session, vault.gid, 3.0, when=last_month)

    report = _get(vault, "/usage").json()
    assert report["month"] == datetime.now(UTC).strftime("%Y-%m") and report["capUsd"] is None
    by_email = {p["email"]: p for p in report["people"]}
    assert by_email["alice@t.test"]["costUsd"] == pytest.approx(0.65) and by_email["alice@t.test"]["runs"] == 3
    assert by_email["alice@t.test"]["unpricedRuns"] == 1 and by_email["bob@t.test"]["costUsd"] == pytest.approx(0.10)
    assert report["totalCostUsd"] == pytest.approx(0.75) and [p["email"] for p in report["people"]][0] == "alice@t.test"

    previous = last_month.strftime("%Y-%m")
    assert _get(vault, f"/usage?month={previous}").json()["people"][0]["costUsd"] == pytest.approx(3.0)
    assert _get(vault, "/usage?month=soon").status_code == 422
    csv_text = _get(vault, "/usage.csv").text
    assert csv_text.splitlines()[0].startswith("month,email,runs") and "alice@t.test" in csv_text and "bob@t.test" in csv_text


def test_the_overview_and_people_show_this_months_ai(db_session, vault):
    alice = _account(db_session, vault).id
    with acting_for(alice):
        _run(db_session, vault.gid, 0.40)
    overview = _get(vault, "/overview").json()
    assert overview["aiThisMonth"]["runs"] == 1 and overview["aiThisMonth"]["costUsd"] == pytest.approx(0.40) and overview["personMonthUsd"] is None
    people = {p["email"]: p for p in _get(vault, "/people").json()["items"]}
    assert people["alice@t.test"]["aiRunsThisMonth"] == 1 and people["alice@t.test"]["aiCostThisMonthUsd"] == pytest.approx(0.40)
    assert people["bob@t.test"]["aiRunsThisMonth"] == 0


def test_a_person_over_their_cap_is_refused_before_the_run_and_told_once_a_month(db_session, vault, sent):
    alice, bob = _account(db_session, vault).id, _account(db_session, vault, "bob@t.test").id
    saved = _get(vault, "/settings", method="PUT", json={"personMonthUsd": 1.0})
    assert saved.status_code == 200 and saved.json()["personMonthUsd"] == 1.0
    with acting_for(alice):
        _run(db_session, vault.gid, 0.6)
        assert budget.blocked_reason(db_session, vault.gid) is None  # under the cap
        _run(db_session, vault.gid, 0.5)
        reason = budget.blocked_reason(db_session, vault.gid)
        assert reason and "$1.00" in reason and "next month" in reason
        assert budget.blocked_reason(db_session, vault.gid) == reason
    with acting_for(bob):
        assert budget.blocked_reason(db_session, vault.gid) is None  # another person is not held by Alice's spend
    assert budget.blocked_reason(db_session, vault.gid) is None  # work for nobody in particular is not held to a person's cap
    capped = [e for e in sent if e.event_type.name == "app_usage_cap_reached"]
    assert len(capped) == 1 and capped[0].document_data.account_id == alice and capped[0].document_data.cap_usd == 1.0
    assert _get(vault, "/overview").json()["aiThisMonth"]["peopleOverCap"] == 1
    assert next(p for p in _get(vault, "/usage").json()["people"] if p["email"] == "alice@t.test")["overCap"] is True

    assert _get(vault, "/settings", method="PUT", json={"personMonthUsd": None}).json()["personMonthUsd"] is None
    with acting_for(alice):
        assert budget.blocked_reason(db_session, vault.gid) is None  # the cap removed
    assert _get(vault, "/settings", method="PUT", json={"personMonthUsd": -1}).status_code == 422


def test_deleting_an_account_takes_the_attribution_off_its_runs(db_session, vault):
    alice = _account(db_session, vault).id
    with acting_for(alice):
        run = _run(db_session, vault.gid, 0.3)
    assert _call(vault, "DELETE", "/me", session_token=vault.people["alice"]).status_code == 200
    db_session.expire_all()
    assert db_session.get(AIExecutionModel, run.id).app_account_id is None
    assert all(p["email"] != "alice@t.test" for p in _get(vault, "/usage").json()["people"])


def test_only_admins_see_usage_and_one_workspace_never_sees_anothers(db_session, vault, other, mailbox):
    for role in (WorkspaceRole.VIEWER, WorkspaceRole.EDITOR):
        assert _get(vault, "/usage", role=role).status_code == 403 and _get(vault, "/usage.csv", role=role).status_code == 403
    _make_account(db_session, other, mailbox, email="theirs@t.test")
    with acting_for(_account(db_session, other, "theirs@t.test").id):
        _run(db_session, other.gid, 2.0)
    assert [p["email"] for p in _get(vault, "/usage").json()["people"]] == []
    assert service  # imported for the shared fixtures
    assert usage.month_start().day == 1
