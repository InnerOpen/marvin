"""The ``person`` entry-type field: a workspace member by user id, the member check when a person is newly chosen (and not for one who left), the
people list the picker uses, and the AI leaving the field alone."""

import uuid

import pytest

from marvin.db.models.users.workspace_members import WorkspaceMembers
from marvin.schemas.platform.entry_type_schema import EntryTypeSchemaDefinition, PersonFieldSchema
from marvin.services.ai.compose import entry_type_to_output_schema
from marvin.services.content_validator import ContentValidationError, validate_entry_content
from tests import _content_role_gates as gates
from tests._workspaces import add_user

P = gates.P
workspace = gates.workspace  # fixture: a workspace with a signed-in user (`uid`) and one other (`other`)
SOMEONE = "3f2b8a52-6c1d-4d0e-9a57-0e1c2d3e4f50"


def _schema(**extra) -> EntryTypeSchemaDefinition:
    return EntryTypeSchemaDefinition.model_validate({"fields": [{"key": "owner", "label": "Owner", "type": "person", **extra}]})


# The field and its shape.


def test_a_person_is_part_of_the_schema():
    assert isinstance(_schema().fields[0], PersonFieldSchema)


def test_a_user_id_is_accepted_in_any_uuid_spelling():
    validate_entry_content(_schema(), {"owner": SOMEONE})
    validate_entry_content(_schema(), {"owner": SOMEONE.upper()})
    validate_entry_content(_schema(), {"owner": SOMEONE.replace("-", "")})


def test_nobody_is_not_set_and_is_accepted_unless_required():
    validate_entry_content(_schema(), {"owner": None})
    with pytest.raises(ContentValidationError, match="Required field is missing or null"):
        validate_entry_content(_schema(required=True), {"owner": None})


@pytest.mark.parametrize("value", ["", "Jared", "not-a-uuid", 5, True, ["x"], {"id": SOMEONE}, SOMEONE + "0"])
def test_only_a_user_id_is_a_person(value):
    with pytest.raises(ContentValidationError):
        validate_entry_content(_schema(), {"owner": value})


def test_a_default_must_be_a_user_id():
    assert _schema(defaultValue=SOMEONE).fields[0].default_value == SOMEONE
    for bad in ("Jared", 5, ""):
        with pytest.raises(ValueError, match="person field's default"):
            _schema(defaultValue=bad)


def test_the_ai_is_not_asked_to_make_up_a_member():
    schema = EntryTypeSchemaDefinition.model_validate(
        {"fields": [{"key": "owner", "label": "Owner", "type": "person"}, {"key": "note", "label": "Note", "type": "text"}]}
    )
    props = entry_type_to_output_schema(schema, "Task")["properties"]
    assert "owner" not in props
    assert "note" in props


# The people list.


def _member(db_session, workspace, user_id, role="ADMIN"):
    db_session.execute(WorkspaceMembers.__table__.insert().values(id=uuid.uuid4(), user_id=user_id, group_id=workspace.gid, workspace_role=role))
    db_session.commit()


def test_the_people_list_is_the_workspaces_members_by_name_and_nothing_more(workspace, db_session):
    _member(db_session, workspace, workspace.uid)
    _member(db_session, workspace, workspace.other, "VIEWER")
    outsider = uuid.uuid4()
    add_user(db_session, workspace.gid, outsider, f"{workspace.slug}-out")  # a user of this workspace's home, but not a member
    db_session.commit()
    client = gates._sign_in(workspace, gates.V)  # even a viewer may read it: the entry form needs it
    response = client.get(f"{P}/people")
    assert response.status_code == 200, response.text
    people = response.json()
    assert {p["id"] for p in people} == {str(workspace.uid), str(workspace.other)}
    assert all(set(p) == {"id", "name"} for p in people)
    assert all(p["name"] == "Test User" for p in people)
    assert "@t.test" not in response.text


def test_a_member_without_a_name_is_listed_by_their_username(workspace, db_session):
    from marvin.db.models.users.users import Users

    _member(db_session, workspace, workspace.uid)
    db_session.query(Users).filter(Users.id == workspace.uid).update({"full_name": "  "})
    db_session.commit()
    client = gates._sign_in(workspace, gates.AD)
    assert client.get(f"{P}/people").json() == [{"id": str(workspace.uid), "name": workspace.slug}]


def test_a_workspace_with_no_members_offers_nobody(workspace):
    assert gates._sign_in(workspace, gates.AD).get(f"{P}/people").json() == []


# The member check when an entry is saved.


def _type(client):
    made = client.post(f"{P}/entry-types", json={"name": "Task", "schemaJson": {"fields": [{"key": "owner", "label": "Owner", "type": "person"}]}})
    assert made.status_code in (200, 201), made.text
    return made.json()["id"]


def test_a_member_can_be_chosen_and_a_stranger_cannot(workspace, db_session):
    _member(db_session, workspace, workspace.uid)
    _member(db_session, workspace, workspace.other, "EDITOR")
    client = gates._sign_in(workspace, gates.AD)
    type_id = _type(client)
    ok = client.post(f"{P}/entries", json={"entry_type_id": type_id, "title": "Mine", "data_json": {"owner": str(workspace.other)}})
    assert ok.status_code in (200, 201), ok.text
    assert ok.json()["dataJson"]["owner"] == str(workspace.other)
    stranger = client.post(f"{P}/entries", json={"entry_type_id": type_id, "title": "Theirs", "data_json": {"owner": str(uuid.uuid4())}})
    assert stranger.status_code == 400, stranger.text
    assert "not a member of this workspace" in stranger.text
    nobody = client.post(f"{P}/entries", json={"entry_type_id": type_id, "title": "Nobody", "data_json": {"owner": None}})
    assert nobody.status_code in (200, 201), nobody.text
    not_an_id = client.post(f"{P}/entries", json={"entry_type_id": type_id, "title": "Bad", "data_json": {"owner": "Jared"}})
    assert not_an_id.status_code == 400, not_an_id.text


def test_changing_to_a_stranger_is_refused_but_an_unchanged_person_who_left_does_not_lock_the_entry(workspace, db_session):
    _member(db_session, workspace, workspace.uid)
    _member(db_session, workspace, workspace.other, "EDITOR")
    client = gates._sign_in(workspace, gates.AD)
    type_id = _type(client)
    made = client.post(f"{P}/entries", json={"entry_type_id": type_id, "title": "Task", "data_json": {"owner": str(workspace.other)}})
    entry_id = made.json()["id"]
    # The owner leaves the workspace.
    db_session.query(WorkspaceMembers).filter(WorkspaceMembers.user_id == workspace.other, WorkspaceMembers.group_id == workspace.gid).delete()
    db_session.commit()
    kept = client.patch(f"{P}/entries/{entry_id}", json={"title": "Task, renamed", "data_json": {"owner": str(workspace.other)}})
    assert kept.status_code == 200, kept.text
    assert kept.json()["dataJson"]["owner"] == str(workspace.other)
    swapped = client.patch(f"{P}/entries/{entry_id}", json={"data_json": {"owner": str(uuid.uuid4())}})
    assert swapped.status_code == 400, swapped.text
    to_member = client.patch(f"{P}/entries/{entry_id}", json={"data_json": {"owner": str(workspace.uid)}})
    assert to_member.status_code == 200, to_member.text
    cleared = client.patch(f"{P}/entries/{entry_id}", json={"data_json": {"owner": None}})
    assert cleared.status_code == 200, cleared.text
