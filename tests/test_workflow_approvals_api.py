"""Approvals over HTTP: `GET /api/automations/approvals` lists the runs waiting for the caller, and
`POST /api/automations/approvals/{id}/decide` lets the run go on (services/automation/approvals.py)."""

import uuid

from fastapi.testclient import TestClient

from marvin.app import app
from marvin.db.models.users.roles import WorkspaceRole
from tests import _workflow_approvals_api
from tests._workflow_approvals_api import APPROVALS, _resume_inline, _sign_in_as_real_editor, _waiting_run
from tests._workflow_library_api import _sign_in, ws  # noqa: F401 — the fixture

runs_cleared = _workflow_approvals_api.runs_cleared


def test_an_editor_sees_and_decides_a_waiting_run(ws, monkeypatch):  # noqa: F811
    from marvin.db.models.platform.entries import Entries

    _resume_inline(ws, monkeypatch)
    entry = _waiting_run(ws)
    uid = _sign_in_as_real_editor(ws)
    client = TestClient(app)

    (waiting,) = client.get(APPROVALS).json()
    assert (waiting["message"], waiting["entryTitle"], waiting["approvers"], waiting["status"]) == (
        "Feature “Spring sale”?",
        "Spring sale",
        "editor",
        "pending",
    )

    decided = client.post(f"{APPROVALS}/{waiting['id']}/decide", json={"decision": "deny", "note": "Not this week"})
    assert decided.status_code == 200 and decided.json()["status"] == "denied" and decided.json()["note"] == "Not this week"
    ws.session.expire_all()
    assert ws.session.get(Entries, entry.id).metadata_json["decision"] == "denied"
    assert client.get(APPROVALS).json() == []
    assert client.post(f"{APPROVALS}/{waiting['id']}/decide", json={"decision": "approve"}).status_code == 409
    assert decided.json()["decidedBy"] == str(uid)


def test_an_author_may_not(ws):  # noqa: F811
    _waiting_run(ws)
    _sign_in(ws.gid, WorkspaceRole.AUTHOR)
    assert TestClient(app).get(APPROVALS).status_code == 403


def test_a_choice_travels_through_the_api(ws):  # noqa: F811
    from marvin.db.models.groups.workflow_approvals import WorkflowApprovalModel

    _waiting_run(ws)
    row = ws.session.query(WorkflowApprovalModel).filter_by(group_id=ws.gid).one()
    row.choices = ["Dawn", "Dusk"]
    ws.session.commit()
    _sign_in_as_real_editor(ws)
    client = TestClient(app)

    (waiting,) = client.get(APPROVALS).json()
    assert waiting["choices"] == ["Dawn", "Dusk"] and waiting["choice"] is None
    assert client.post(f"{APPROVALS}/{waiting['id']}/decide", json={"decision": "approve"}).status_code == 422
    decided = client.post(f"{APPROVALS}/{waiting['id']}/decide", json={"decision": "approve", "choice": "Dusk"})
    assert decided.status_code == 200 and (decided.json()["status"], decided.json()["choice"]) == ("approved", "Dusk")


def test_the_decided_list_keeps_each_note_with_who_and_when(ws, monkeypatch):  # noqa: F811
    _resume_inline(ws, monkeypatch)
    _waiting_run(ws)
    uid = _sign_in_as_real_editor(ws)
    client = TestClient(app)

    assert client.get(f"{APPROVALS}?state=decided").json() == []  # nothing is settled yet
    (waiting,) = client.get(APPROVALS).json()
    client.post(f"{APPROVALS}/{waiting['id']}/decide", json={"decision": "deny", "note": "Not this week"})

    assert client.get(APPROVALS).json() == []  # no longer waiting
    (row,) = client.get(f"{APPROVALS}?state=decided").json()
    assert (row["id"], row["status"], row["note"], row["decidedBy"]) == (waiting["id"], "denied", "Not this week", str(uid))
    assert row["decidedByName"] and row["decidedAt"] and row["message"] == "Feature “Spring sale”?"
    assert client.get(f"{APPROVALS}?state=nonsense").status_code == 422


def test_an_author_may_not_read_the_decided_list(ws):  # noqa: F811
    _waiting_run(ws)
    _sign_in(ws.gid, WorkspaceRole.AUTHOR)
    assert TestClient(app).get(f"{APPROVALS}?state=decided").status_code == 403


# ── filters: a page asks for its own cards, not the workspace's oldest hundred ──


def _asked(ws, entry_id=None, *, automation_id=None, execution_id=None, n: int = 1, minutes_ago: int = 0):  # noqa: F811
    """`n` approvals waiting (rows as `park` writes them), for a page to find among the rest."""
    from datetime import UTC, datetime, timedelta

    from marvin.db.models.groups.automations import WorkspaceAutomationModel
    from marvin.db.models.groups.workflow_approvals import WorkflowApprovalModel
    from marvin.services.automation.authz import ROLE_EDITOR

    automation_id = automation_id or ws.session.query(WorkspaceAutomationModel).filter_by(group_id=ws.gid, slug="sign-off").one().id
    rows = [
        WorkflowApprovalModel(
            session=ws.session,
            group_id=ws.gid,
            automation_id=automation_id,
            execution_id=execution_id,
            step_index=0,
            message=f"Keep take {i}?",
            min_role=ROLE_EDITOR,
            entry_id=entry_id,
            expires_at=datetime.now(UTC) + timedelta(hours=72),
        )
        for i in range(n)
    ]
    ws.session.add_all(rows)
    ws.session.flush()
    for row in rows:
        row.created_at = datetime.now(UTC) - timedelta(minutes=minutes_ago)
    ws.session.commit()
    return rows


def _other_workflow(ws):  # noqa: F811
    from marvin.db.models.groups.automations import WorkspaceAutomationModel

    row = WorkspaceAutomationModel(session=ws.session, group_id=ws.gid, name="Covers", slug="covers", enabled=True, definition={"actions": []})
    ws.session.add(row)
    ws.session.commit()
    return row


def test_the_list_filters_by_workflow_slug(ws):  # noqa: F811
    _waiting_run(ws)
    _asked(ws, automation_id=_other_workflow(ws).id)
    client = TestClient(app)

    assert [a["automationSlug"] for a in client.get(f"{APPROVALS}?automation=covers").json()] == ["covers"]
    assert [a["automationSlug"] for a in client.get(f"{APPROVALS}?automation=sign-off").json()] == ["sign-off"]
    assert client.get(f"{APPROVALS}?automation=no-such").json() == []


def test_the_list_filters_by_entries(ws):  # noqa: F811
    entry = _waiting_run(ws)
    first, second = uuid.uuid4(), uuid.uuid4()
    _asked(ws, first)
    _asked(ws, second)
    client = TestClient(app)

    assert [a["entryId"] for a in client.get(f"{APPROVALS}?entry_id={entry.id}").json()] == [str(entry.id)]
    assert {a["entryId"] for a in client.get(f"{APPROVALS}?entry_id={first}&entry_id={second}").json()} == {str(first), str(second)}
    too_many = "&".join(f"entry_id={uuid.uuid4()}" for _ in range(51))
    assert client.get(f"{APPROVALS}?{too_many}").status_code == 422


def test_the_list_filters_by_the_run_that_asked_and_each_card_names_it(ws):  # noqa: F811
    from marvin.db.models.groups.automation_executions import AutomationExecutionModel

    _waiting_run(ws)
    _asked(ws)
    run = ws.session.query(AutomationExecutionModel).filter_by(group_id=ws.gid, automation_slug="sign-off").one()

    (card,) = TestClient(app).get(f"{APPROVALS}?execution_id={run.id}").json()

    assert (card["executionId"], card["message"]) == (str(run.id), "Feature “Spring sale”?")


def test_the_filters_narrow_together_and_apply_to_the_decided_list(ws, monkeypatch):  # noqa: F811
    _resume_inline(ws, monkeypatch)
    entry = _waiting_run(ws)
    _asked(ws, entry.id, automation_id=_other_workflow(ws).id)
    _sign_in_as_real_editor(ws)
    client = TestClient(app)

    (card,) = client.get(f"{APPROVALS}?automation=sign-off&entry_id={entry.id}").json()
    assert card["automationSlug"] == "sign-off"
    assert client.get(f"{APPROVALS}?automation=sign-off&entry_id={uuid.uuid4()}").json() == []

    client.post(f"{APPROVALS}/{card['id']}/decide", json={"decision": "deny"})
    assert [a["id"] for a in client.get(f"{APPROVALS}?state=decided&automation=sign-off").json()] == [card["id"]]
    assert client.get(f"{APPROVALS}?state=decided&automation=covers").json() == []


def test_a_card_past_the_first_hundred_is_found_with_a_filter(ws):  # noqa: F811
    entry = _waiting_run(ws)
    _asked(ws, n=100, minutes_ago=60)  # a hundred older ones: the list is oldest first and stops at a hundred
    client = TestClient(app)

    unfiltered = client.get(APPROVALS).json()
    assert len(unfiltered) == 100 and str(entry.id) not in {a["entryId"] for a in unfiltered}

    assert [a["entryId"] for a in client.get(f"{APPROVALS}?entry_id={entry.id}").json()] == [str(entry.id)]


# ── a long question: a short message to read, the whole of it folded away ──


def test_a_card_carries_the_detail_beside_its_message(ws):  # noqa: F811
    from marvin.db.models.groups.workflow_approvals import WorkflowApprovalModel

    _waiting_run(ws)
    ws.session.query(WorkflowApprovalModel).filter_by(group_id=ws.gid).update({"detail": "The whole prompt, every line of it."})
    ws.session.commit()

    (card,) = TestClient(app).get(APPROVALS).json()

    assert (card["message"], card["detail"]) == ("Feature “Spring sale”?", "The whole prompt, every line of it.")


def test_a_cards_boxes_travel_through_the_api_and_the_decided_card_shows_what_changed(ws, monkeypatch):  # noqa: F811
    from marvin.db.models.groups.workflow_approvals import WorkflowApprovalModel

    _resume_inline(ws, monkeypatch)
    _waiting_run(ws)
    box = {"name": "prompt", "label": "Prompt", "type": "textarea", "value": "A knife on a board.", "max_length": 100, "required": True}
    ws.session.query(WorkflowApprovalModel).filter_by(group_id=ws.gid).update({"fields": [box], "carry": {"redo": "Redo"}})
    ws.session.commit()
    _sign_in_as_real_editor(ws)
    client = TestClient(app)

    (card,) = client.get(APPROVALS).json()
    assert card["fields"] == [{**{k: v for k, v in box.items() if k != "max_length"}, "maxLength": 100, "carried": False}]
    assert (card["fieldValues"], card["editedFields"], card["redo"]) == (None, [], "Redo")
    refused = client.post(f"{APPROVALS}/{card['id']}/decide", json={"decision": "approve", "fields": {"tone": "x"}})
    assert refused.status_code == 422 and "no field “tone”" in refused.json()["detail"]

    decided = client.post(f"{APPROVALS}/{card['id']}/decide", json={"decision": "approve", "fields": {"prompt": "A cleaver."}}).json()

    assert (decided["status"], decided["fieldValues"], decided["editedFields"]) == ("approved", {"prompt": "A cleaver."}, ["prompt"])
    assert decided["fields"][0]["value"] == "A knife on a board."  # the text as asked stays beside it


def test_several_are_answered_at_once_and_each_says_how_it_went(ws, monkeypatch):  # noqa: F811
    _resume_inline(ws, monkeypatch)
    _waiting_run(ws)
    _sign_in_as_real_editor(ws)
    client = TestClient(app)
    (card,) = client.get(APPROVALS).json()
    stranger = str(uuid.uuid4())

    done = client.post(f"{APPROVALS}/decide-many", json={"decision": "approve", "items": [{"id": card["id"]}, {"id": stranger}]})

    assert done.status_code == 200
    assert done.json() == [
        {"id": card["id"], "status": "approved", "error": None, "code": None},
        {"id": stranger, "status": None, "error": "No such approval.", "code": 404},
    ]
    assert client.post(f"{APPROVALS}/decide-many", json={"decision": "approve", "items": []}).status_code == 422


# ── one workflow's state, for a page that offers to run it ──

STATE = "/api/automations/state"


def test_an_editor_reads_a_workflows_state_but_may_not_run_it(ws):  # noqa: F811
    from marvin.db.models.groups.automations import WorkspaceAutomationModel

    _waiting_run(ws)
    _sign_in(ws.gid, WorkspaceRole.EDITOR)

    state = TestClient(app).get(f"{STATE}?slug=sign-off").json()

    workflow = ws.session.query(WorkspaceAutomationModel).filter_by(group_id=ws.gid, slug="sign-off").one()
    assert state == {"found": True, "id": str(workflow.id), "enabled": True, "name": "Sign-off", "canRun": False}


def test_an_admin_may_run_an_enabled_workflow_and_not_a_disabled_one(ws):  # noqa: F811
    from marvin.db.models.groups.automations import WorkspaceAutomationModel

    _waiting_run(ws)
    client = TestClient(app)
    assert client.get(f"{STATE}?slug=sign-off").json()["canRun"] is True

    ws.session.query(WorkspaceAutomationModel).filter_by(group_id=ws.gid, slug="sign-off").update({"enabled": False})
    ws.session.commit()

    off = client.get(f"{STATE}?slug=sign-off").json()
    assert (off["found"], off["enabled"], off["name"], off["canRun"]) == (True, False, "Sign-off", False)


def test_a_slug_no_workflow_has_is_not_found_and_an_author_may_not_ask(ws):  # noqa: F811
    client = TestClient(app)
    assert client.get(f"{STATE}?slug=no-such").json() == {"found": False, "id": None, "enabled": False, "name": None, "canRun": False}
    assert client.get(STATE).status_code == 422

    _sign_in(ws.gid, WorkspaceRole.AUTHOR)
    assert client.get(f"{STATE}?slug=no-such").status_code == 403
