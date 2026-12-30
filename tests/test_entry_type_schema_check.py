"""Saving an entry type through the API refuses field settings the server cannot read, and says which field and setting; what is stored, and what
internal callers (seeding, blueprints, imports) write, is not refused."""

from marvin.services.entry_type_schema_check import MAX_SHOWN, schema_problems
from tests import _content_role_gates as gates

P = gates.P
workspace = gates.workspace  # fixture: a workspace with a signed-in user


def _fields(*fields):
    return {"fields": list(fields)}


GOOD = {"key": "note", "label": "Note", "type": "text"}


# The messages.


def test_good_settings_have_no_problems():
    assert schema_problems(_fields(GOOD, {"key": "p", "label": "P", "type": "money", "currency": "EUR"})) == []
    assert schema_problems({"fields": []}) == []
    assert schema_problems({}) == []


def test_a_bad_setting_names_the_field_and_the_setting():
    problems = schema_problems(_fields(GOOD, {"key": "price", "label": "Price", "type": "money", "currency": "ZZZ"}))
    assert len(problems) == 1
    assert problems[0].startswith("Field 'price': currency: ")
    assert "not a currency code" in problems[0]
    assert "Value error" not in problems[0]


def test_a_setting_out_of_range_says_so():
    (line,) = schema_problems(_fields({"key": "s", "label": "S", "type": "rating", "max": 11}))
    assert line.startswith("Field 's': max: ")


def test_a_field_type_the_server_does_not_know_is_said_in_words():
    assert schema_problems(_fields({"key": "x", "label": "X", "type": "swatch"})) == ["Field 'x': 'swatch' is not a field type this server knows"]


def test_the_common_problems_are_in_plain_words():
    (key,) = schema_problems(_fields({"key": "2nd fabric", "label": "2nd fabric", "type": "text"}))
    assert key.startswith("Field '2nd fabric': key: a key starts with a letter or an underscore")
    assert "pattern" not in key
    (label,) = schema_problems(_fields({"key": "x", "label": "", "type": "text"}))
    assert label == "Field 'x': label: a label cannot be empty"
    (missing,) = schema_problems(_fields({"label": "No key", "type": "text"}))
    assert missing == "Field 1: key: this is required"


def test_a_field_with_no_type_needs_one():
    assert schema_problems(_fields({"key": "x", "label": "X"})) == ["Field 'x': it needs a type"]


def test_a_field_without_a_key_is_found_by_its_place():
    (line,) = schema_problems(_fields(GOOD, {"label": "No key", "type": "text"}))
    assert line.startswith("Field 2: key: ")


def test_a_schema_that_is_not_an_object_or_has_no_list_of_fields_is_said_too():
    assert schema_problems("fields")
    assert schema_problems({"fields": "nope"})


def test_many_problems_are_cut_short_with_a_count():
    bad = [{"key": f"f{i}", "label": "F", "type": "nonsense"} for i in range(MAX_SHOWN + 3)]
    lines = schema_problems(_fields(*bad))
    assert len(lines) == MAX_SHOWN + 1
    assert lines[-1] == "and 3 more"


# Through the API.


def _type(client, fields, name="Probe"):
    return client.post(f"{P}/entry-types", json={"name": name, "schemaJson": _fields(*fields)})


def test_creating_with_unreadable_settings_is_refused_and_nothing_is_saved(workspace):
    client = gates._sign_in(workspace, gates.AD)
    refused = _type(client, [GOOD, {"key": "price", "label": "Price", "type": "money", "currency": "ZZZ"}])
    assert refused.status_code == 400, refused.text
    assert "Invalid field settings: Field 'price': currency: " in refused.text
    assert [t["name"] for t in client.get(f"{P}/entry-types").json() if t["name"] == "Probe"] == []
    assert _type(client, [GOOD, {"key": "price", "label": "Price", "type": "money", "currency": "EUR"}]).status_code in (200, 201)


def test_updating_to_unreadable_settings_is_refused_and_the_old_ones_stay(workspace):
    client = gates._sign_in(workspace, gates.AD)
    made = _type(client, [GOOD])
    type_id = made.json()["id"]
    refused = client.patch(f"{P}/entry-types/{type_id}", json={"schemaJson": _fields(GOOD, {"key": "s", "label": "S", "type": "rating", "max": 11})})
    assert refused.status_code == 400, refused.text
    assert "Field 's': max: " in refused.text
    assert client.get(f"{P}/entry-types/{type_id}").json()["schemaJson"] == _fields(GOOD)
    fine = client.patch(f"{P}/entry-types/{type_id}", json={"schemaJson": _fields(GOOD, {"key": "s", "label": "S", "type": "rating", "max": 10})})
    assert fine.status_code == 200, fine.text


def test_changes_that_leave_the_schema_alone_are_not_checked(workspace, db_session):
    from marvin.db.models.platform.entry_types import EntryTypes

    client = gates._sign_in(workspace, gates.AD)
    type_id = _type(client, [GOOD]).json()["id"]
    broken = _fields(GOOD, {"key": "x", "label": "X", "type": "swatch"})
    db_session.query(EntryTypes).filter(EntryTypes.id == type_id).update({"schema_json": broken})  # as an earlier version let it be saved
    db_session.commit()
    assert client.patch(f"{P}/entry-types/{type_id}", json={"description": "renamed"}).status_code == 200
    # Sent back as stored, or re-serialized by the builder (which adds `required: false`), it is let through; a new problem is refused.
    assert client.patch(f"{P}/entry-types/{type_id}", json={"schemaJson": broken}).status_code == 200
    reserialized = _fields({**GOOD, "required": False}, {"key": "x", "label": "X", "type": "swatch", "required": False})
    assert client.patch(f"{P}/entry-types/{type_id}", json={"schemaJson": reserialized}).status_code == 200
    with_new = _fields(GOOD, {"key": "x", "label": "X", "type": "swatch"}, {"key": "r", "label": "R", "type": "rating", "max": 11})
    worse = client.patch(f"{P}/entry-types/{type_id}", json={"schemaJson": with_new})
    assert worse.status_code == 400, worse.text
    assert "Field 'r': max" in worse.text
    assert "swatch" not in worse.text  # what was already wrong is not read out again


def test_internal_callers_are_only_warned(workspace, db_session):
    from marvin.repos.repository_factory import AllRepositories

    repos = AllRepositories(db_session, group_id=workspace.gid)
    made = repos.entry_types.create({"name": "Package type", "schema_json": _fields({"key": "x", "label": "X", "type": "from-a-newer-server"})})
    assert made.name == "Package type"
    assert made.content_schema["fields"][0]["type"] == "from-a-newer-server"
