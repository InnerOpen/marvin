"""A package update can loosen a field its entry type already has (`relax` on an `entry_fields` blueprint).

The contract under test: adding fields stays add-only; `relax` is the one way to change a field that is already there, and it can only
loosen it (required -> optional, or new help text). Nothing else about the field may change, the blueprint is refused when it asks for
more, applying is idempotent, a field the type lacks is skipped, entries already stored are untouched, and the update's preview says which
fields it would loosen. Driven by Screenplay Studio, whose `world` type has a required `slug` and whose `story.world` / `actor.world`
became optional.
"""

import copy
from types import SimpleNamespace

import pytest

from marvin.db.models.platform.entries import Entries
from marvin.db.models.platform.entry_types import EntryTypes
from marvin.schemas.platform.blueprints import Blueprint
from marvin.services.blueprints import already_applied, apply_blueprint
from marvin.services.blueprints import packages as service
from marvin.services.blueprints.packages import PackageError
from tests import _packages
from tests._workspaces import throwaway_workspace

package_workspace = _packages.workspace

WORLD_FIELDS = [
    {"key": "title", "label": "Title", "type": "text", "required": True},
    {"key": "slug", "label": "Slug", "type": "text", "required": True, "helpText": "Repeat the entry's slug here.", "group": "ids"},
    {"key": "notes", "label": "Notes", "type": "textarea", "required": True},
]
STORY_FIELDS = [
    {"key": "world", "label": "World", "type": "text", "required": True},
    {"key": "slug", "label": "Slug", "type": "text", "required": True},
]


def _type(db_session, gid, slug, fields):
    db_session.add(EntryTypes(session=db_session, group_id=gid, name=slug.title(), slug=slug, schema_json={"fields": copy.deepcopy(fields)}))
    db_session.commit()


@pytest.fixture
def workspace(db_session):
    """A workspace with a `world` and a `story` type whose fields are required, and one world entry that already holds data."""
    with throwaway_workspace(db_session, "rx") as ws:
        _type(db_session, ws.gid, "world", WORLD_FIELDS)
        _type(db_session, ws.gid, "story", STORY_FIELDS)
        world = db_session.query(EntryTypes).filter_by(group_id=ws.gid, slug="world").one()
        db_session.add(
            Entries(
                session=db_session,
                group_id=ws.gid,
                entry_type_id=world.id,
                title="Red Hat KT",
                slug="red-hat-kt",
                data_json={"title": "Red Hat KT", "slug": "red-hat-kt"},
            )
        )
        db_session.commit()
        yield SimpleNamespace(id=ws.gid, user_id=ws.uid)


def _fields(db_session, gid, slug="world") -> dict[str, dict]:
    db_session.expire_all()
    row = db_session.query(EntryTypes).filter_by(group_id=gid, slug=slug).one()
    return {f["key"]: f for f in row.schema_json["fields"]}


def _relax(relax, *, entry_type="world", fields=None, slug="studio-relax-world") -> Blueprint:
    payload = {"entry_type": entry_type, "fields": fields or [], "relax": relax}
    return Blueprint(kind="entry_fields", slug=slug, name=slug, payload=payload)


SLUG_OPTIONAL = {"key": "slug", "required": False}


# --- the blueprint is checked ----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "relax",
    [
        [{"key": "slug", "required": False}],
        [{"key": "slug", "helpText": "Not needed: leave this empty."}],
        [{"key": "slug", "required": False, "helpText": "Not needed."}],
        [{"key": "slug", "helpText": ""}],  # clearing the help text is replacing it
        [{"key": "slug", "required": False}, {"key": "notes", "required": False}],
        [{"key": "{{field}}", "required": False}],  # a parameter may name the field, as it may name the type
    ],
)
def test_a_blueprint_that_only_loosens_is_accepted_and_needs_no_fields_of_its_own(relax):
    assert _relax(relax).payload["relax"] == relax


def test_a_blueprint_may_add_fields_and_loosen_others_in_one_go():
    bp = _relax([SLUG_OPTIONAL], fields=[{"key": "extra", "label": "Extra", "type": "text"}])
    assert bp.payload["fields"][0]["key"] == "extra"


def test_a_blueprint_with_neither_fields_nor_submission_nor_relax_is_still_refused():
    with pytest.raises(ValueError, match="payload.fields list.*payload.submission.*payload.relax"):
        Blueprint(kind="entry_fields", slug="x", name="x", payload={"entry_type": "world", "fields": []})


def test_tightening_is_refused():
    with pytest.raises(ValueError, match="only make a field optional.*'slug'.*required: true"):
        _relax([{"key": "slug", "required": True}])


@pytest.mark.parametrize("required", ["false", 0, None, "no"])
def test_required_must_be_the_plain_value_false(required):
    with pytest.raises(ValueError, match="only make a field optional"):
        _relax([{"key": "slug", "required": required}])


@pytest.mark.parametrize("other", ["type", "label", "options", "group", "placeholder", "readOnly", "default_value", "exclusive_with"])
def test_nothing_else_about_a_field_may_change(other):
    with pytest.raises(ValueError, match=rf"loosen a field.*'slug'.*not {other}"):
        _relax([{"key": "slug", "required": False, other: "x"}])


@pytest.mark.parametrize(
    ("relax", "message"),
    [
        ([], "payload.relax must be a non-empty list"),
        ({"key": "slug", "required": False}, "payload.relax must be a non-empty list"),
        (["slug"], "needs the key of the field"),
        ([{"required": False}], "needs the key of the field"),
        ([{"key": "slug"}], "changes nothing"),
        ([{"key": "slug", "required": False}, {"key": "slug", "helpText": "x"}], "names 'slug' twice"),
        ([{"key": "slug", "helpText": 3}], "helpText must be text"),
    ],
)
def test_a_relax_list_that_is_malformed_says_what_is_wrong(relax, message):
    with pytest.raises(ValueError, match=message):
        _relax(relax)


def test_a_field_cannot_be_both_added_and_loosened_by_one_blueprint():
    with pytest.raises(ValueError, match="'slug'.*own fields add"):
        _relax([SLUG_OPTIONAL], fields=[{"key": "slug", "label": "Slug", "type": "text"}])


def test_a_package_refuses_a_blueprint_that_tightens_in_words_a_person_can_act_on():
    manifest = _packages._manifest()
    manifest["blueprints"].append(
        {
            "kind": "entry_fields",
            "slug": "kit-tighten",
            "name": "Tighten",
            "payload": {"entry_type": "beat", "fields": [], "relax": [{"key": "text", "required": True}]},
        }
    )
    with pytest.raises(PackageError, match="only make a field optional"):
        service.parse_manifest(manifest)


# --- applying it -----------------------------------------------------------------------------------------------------------------------


def test_a_required_field_becomes_optional_and_nothing_else_about_the_type_changes(db_session, workspace):
    before_story = _fields(db_session, workspace.id, "story")

    result = apply_blueprint(db_session, workspace.id, _relax([SLUG_OPTIONAL]))
    db_session.commit()

    assert result.updated and not result.created and not result.left
    assert result.detail == "relax: world.slug no longer required"
    fields = _fields(db_session, workspace.id)
    assert fields["slug"] == {**WORLD_FIELDS[1], "required": False}  # same key, label, type, help and group: only `required` moved
    assert fields["title"] == WORLD_FIELDS[0] and fields["notes"] == WORLD_FIELDS[2]  # the type's other fields, still required
    assert list(fields) == ["title", "slug", "notes"]  # and in the same order
    assert _fields(db_session, workspace.id, "story") == before_story  # another type's field of the same name is not touched


def test_entries_already_stored_are_not_touched(db_session, workspace):
    apply_blueprint(db_session, workspace.id, _relax([SLUG_OPTIONAL]))
    db_session.commit()

    db_session.expire_all()
    entry = db_session.query(Entries).filter_by(group_id=workspace.id, slug="red-hat-kt").one()
    assert entry.data_json == {"title": "Red Hat KT", "slug": "red-hat-kt"} and entry.title == "Red Hat KT"


def test_help_text_is_replaced_and_required_stays_when_the_blueprint_does_not_ask(db_session, workspace):
    result = apply_blueprint(db_session, workspace.id, _relax([{"key": "slug", "helpText": "Not needed: leave this empty."}]))

    assert result.updated and result.detail == "relax: world.slug help text replaced"
    slug = _fields(db_session, workspace.id)["slug"]
    assert slug["helpText"] == "Not needed: leave this empty." and slug["required"] is True


def test_both_edits_on_one_field_read_as_one_line(db_session, workspace):
    result = apply_blueprint(db_session, workspace.id, _relax([{"key": "slug", "required": False, "helpText": "Not needed."}]))

    assert result.detail == "relax: world.slug no longer required and its help text replaced"


def test_help_text_goes_under_the_spelling_the_field_already_has(db_session, workspace):
    row = db_session.query(EntryTypes).filter_by(group_id=workspace.id, slug="world").one()
    row.schema_json = {"fields": [{"key": "slug", "label": "Slug", "type": "text", "required": True, "help_text": "old"}]}
    db_session.commit()

    apply_blueprint(db_session, workspace.id, _relax([{"key": "slug", "helpText": "new"}]))

    slug = _fields(db_session, workspace.id)["slug"]
    assert slug["help_text"] == "new" and "helpText" not in slug


def test_applying_again_changes_nothing(db_session, workspace):
    blueprint = _relax([SLUG_OPTIONAL, {"key": "title", "helpText": "A title."}])
    assert not already_applied(db_session, workspace.id, blueprint)  # work to do: not in place yet
    apply_blueprint(db_session, workspace.id, blueprint)
    db_session.commit()
    once = _fields(db_session, workspace.id)

    again = apply_blueprint(db_session, workspace.id, blueprint)
    db_session.commit()

    assert not again.created and not again.updated and again.left == "exists"
    assert _fields(db_session, workspace.id) == once
    assert already_applied(db_session, workspace.id, blueprint)


def test_a_field_the_type_lacks_is_skipped_without_a_word(db_session, workspace):
    blueprint = _relax([{"key": "nope", "required": False}])
    assert already_applied(db_session, workspace.id, blueprint)  # nothing to loosen counts as in place

    result = apply_blueprint(db_session, workspace.id, blueprint)

    assert not result.created and not result.updated and "nope" not in result.detail
    assert _fields(db_session, workspace.id) == {f["key"]: f for f in WORLD_FIELDS}


def test_the_field_that_is_there_is_loosened_when_a_missing_one_is_skipped_beside_it(db_session, workspace):
    result = apply_blueprint(db_session, workspace.id, _relax([{"key": "nope", "required": False}, SLUG_OPTIONAL]))

    assert result.detail == "relax: world.slug no longer required"


def test_a_field_that_is_already_optional_is_never_tightened_or_given_a_required_key(db_session, workspace):
    row = db_session.query(EntryTypes).filter_by(group_id=workspace.id, slug="world").one()
    row.schema_json = {
        "fields": [{"key": "slug", "label": "Slug", "type": "text", "required": False}, {"key": "bare", "label": "Bare", "type": "text"}]
    }
    db_session.commit()
    before = _fields(db_session, workspace.id)

    result = apply_blueprint(db_session, workspace.id, _relax([SLUG_OPTIONAL, {"key": "bare", "required": False}]))

    assert not result.updated and _fields(db_session, workspace.id) == before
    assert "required" not in before["bare"] and "required" not in _fields(db_session, workspace.id)["bare"]


def test_even_a_blueprint_built_around_the_check_cannot_tighten(db_session, workspace):
    row = db_session.query(EntryTypes).filter_by(group_id=workspace.id, slug="world").one()
    row.schema_json = {"fields": [{"key": "slug", "label": "Slug", "type": "text", "required": False}]}
    db_session.commit()
    sneaky = Blueprint.model_construct(
        kind="entry_fields", slug="x", name="x", source="core", parameters=[], requires=[], required=False,
        payload={"entry_type": "world", "fields": [], "relax": [{"key": "slug", "required": True}]},
    )  # fmt: skip

    apply_blueprint(db_session, workspace.id, sneaky)

    assert _fields(db_session, workspace.id)["slug"]["required"] is False


def test_added_fields_and_loosened_ones_are_both_reported(db_session, workspace):
    blueprint = _relax([SLUG_OPTIONAL], fields=[{"key": "extra", "label": "Extra", "type": "text"}])

    result = apply_blueprint(db_session, workspace.id, blueprint)

    assert result.created and not result.updated  # what it does to the type's fields is still adding
    assert result.detail == "added extra to 'world'; relax: world.slug no longer required"
    fields = _fields(db_session, workspace.id)
    assert fields["slug"]["required"] is False and list(fields) == ["title", "slug", "notes", "extra"]


def test_plain_entry_fields_still_only_append(db_session, workspace):
    plain = Blueprint(
        kind="entry_fields",
        slug="plain",
        name="plain",
        payload={
            "entry_type": "world",
            "fields": [{"key": "slug", "label": "Other label", "type": "text"}, {"key": "extra", "label": "Extra", "type": "text"}],
        },
    )

    result = apply_blueprint(db_session, workspace.id, plain)

    assert result.created and result.detail == "added extra to 'world'"
    fields = _fields(db_session, workspace.id)
    assert fields["slug"] == WORLD_FIELDS[1] and fields["slug"]["required"] is True  # a declared key that exists is never changed
    again = apply_blueprint(db_session, workspace.id, plain)
    assert again.left == "exists" and "already has every field and setting" in again.detail  # and "exists", not "current"


def test_the_type_a_blueprint_names_must_exist_even_to_loosen(db_session, workspace):
    result = apply_blueprint(db_session, workspace.id, _relax([SLUG_OPTIONAL], entry_type="nowhere"))

    assert not result.updated and not result.created and "nowhere" in result.detail


# --- through a package: the preview, the update, an older installed type --------------------------------------------------------------


def _studio(version="1", *, world_slug_required=True, relax=(), keep_declaring_required=True) -> dict:
    """A small Studio: `world` (a required slug), `story` (a required world), and whatever `relax` blueprints the version carries."""
    world_slug = {"key": "slug", "label": "Slug", "type": "text", "required": world_slug_required}
    story_world = {"key": "world", "label": "World", "type": "text", "required": keep_declaring_required}
    blueprints = [
        {
            "kind": "entry_type",
            "slug": "world",
            "name": "World",
            "payload": {"name": "World", "schema_json": {"fields": [WORLD_FIELDS[0], world_slug]}},
        },
        {"kind": "entry_type", "slug": "story", "name": "Story", "payload": {"name": "Story", "schema_json": {"fields": [story_world]}}},
    ]
    for entry_type, edits in relax:
        blueprints.append(
            {
                "kind": "entry_fields",
                "slug": f"studio-relax-{entry_type}",
                "name": f"Relax {entry_type}",
                "payload": {"entry_type": entry_type, "fields": [], "relax": edits},
            }
        )
    return {"format": 1, "slug": "studio", "name": "Studio", "version": version, "blueprints": blueprints}


STUDIO_RELAX = (
    ("world", [{"key": "slug", "required": False, "helpText": "Not needed: leave this empty."}]),
    ("story", [{"key": "world", "required": False}]),
)


def _install(db_session, workspace, manifest):
    service.install(db_session, workspace.id, service.parse_manifest(manifest), actor_id=workspace.user_id)
    db_session.commit()


def _item(result, slug):
    return next(i for i in result.items if i.slug == slug)


def test_an_update_of_an_older_installed_type_loosens_it_and_reports_each_field(db_session, package_workspace):
    ws = package_workspace
    _install(db_session, ws, _studio("1"))
    assert _fields(db_session, ws.id)["slug"]["required"] is True and _fields(db_session, ws.id, "story")["world"]["required"] is True

    # v2 still declares the old `required: true` on its entry types, as an older file did, and adds the relax blueprints.
    result = service.update(db_session, ws.id, service.parse_manifest(_studio("2", relax=STUDIO_RELAX)), actor_id=ws.user_id)
    db_session.commit()

    assert (
        _fields(db_session, ws.id)["slug"]["required"] is False and _fields(db_session, ws.id)["slug"]["helpText"] == "Not needed: leave this empty."
    )
    assert _fields(db_session, ws.id, "story")["world"]["required"] is False  # still false after the entry_type pass that follows
    world, story = _item(result, "studio-relax-world"), _item(result, "studio-relax-story")
    assert (world.status, story.status) == ("updated", "updated")
    assert world.detail == "relax: world.slug no longer required and its help text replaced"
    assert story.detail == "relax: story.world no longer required"
    assert _item(result, "world").status == "current" and _item(result, "story").status == "current"  # the types themselves had nothing to add
    assert result.updated == 2 and result.current == 2


def test_the_preview_lists_what_would_be_loosened_and_changes_nothing(db_session, package_workspace):
    ws = package_workspace
    _install(db_session, ws, _studio("1"))

    result = service.update(db_session, ws.id, service.parse_manifest(_studio("2", relax=STUDIO_RELAX)), preview_only=True, actor_id=ws.user_id)

    assert [(i.slug, i.status) for i in result.items if i.kind == "entry_fields"] == [
        ("studio-relax-world", "update"),
        ("studio-relax-story", "update"),
    ]
    assert "relax: story.world no longer required" in _item(result, "studio-relax-story").detail
    assert _fields(db_session, ws.id)["slug"]["required"] is True and _fields(db_session, ws.id, "story")["world"]["required"] is True  # rolled back


def test_an_update_run_twice_loosens_once_and_then_reads_as_current(db_session, package_workspace):
    ws = package_workspace
    _install(db_session, ws, _studio("1"))
    newer = service.parse_manifest(_studio("2", relax=STUDIO_RELAX))
    service.update(db_session, ws.id, newer, actor_id=ws.user_id)
    db_session.commit()
    once = (_fields(db_session, ws.id), _fields(db_session, ws.id, "story"))

    again = service.update(db_session, ws.id, newer, actor_id=ws.user_id)
    db_session.commit()

    assert [(i.slug, i.status) for i in again.items if i.kind == "entry_fields"] == [
        ("studio-relax-world", "current"),
        ("studio-relax-story", "current"),
    ]
    assert (again.updated, again.created) == (0, 0)
    assert (_fields(db_session, ws.id), _fields(db_session, ws.id, "story")) == once


def test_a_field_someone_already_unticked_by_hand_is_current_not_changed(db_session, package_workspace):
    ws = package_workspace
    _install(db_session, ws, _studio("1"))
    row = db_session.query(EntryTypes).filter_by(group_id=ws.id, slug="story").one()
    row.schema_json = {"fields": [{"key": "world", "label": "My own label", "type": "text", "required": False}]}
    db_session.commit()

    result = service.update(
        db_session, ws.id, service.parse_manifest(_studio("2", relax=[("story", [{"key": "world", "required": False}])])), actor_id=ws.user_id
    )
    db_session.commit()

    item = _item(result, "studio-relax-story")
    assert item.status == "current" and result.current >= 1
    assert _fields(db_session, ws.id, "story")["world"] == {"key": "world", "label": "My own label", "type": "text", "required": False}


def test_an_update_names_only_the_fields_it_changed_when_some_already_match(db_session, package_workspace):
    ws = package_workspace
    _install(db_session, ws, _studio("1"))
    row = db_session.query(EntryTypes).filter_by(group_id=ws.id, slug="world").one()
    row.schema_json = {"fields": [{**WORLD_FIELDS[0], "required": False}, {**WORLD_FIELDS[1]}]}
    db_session.commit()
    both = [("world", [{"key": "title", "required": False}, {"key": "slug", "required": False}])]

    result = service.update(db_session, ws.id, service.parse_manifest(_studio("2", relax=both)), actor_id=ws.user_id)

    assert _item(result, "studio-relax-world").detail == "relax: world.slug no longer required"


def test_an_update_naming_a_field_the_type_does_not_have_skips_it_and_reports_current(db_session, package_workspace):
    ws = package_workspace
    _install(db_session, ws, _studio("1"))
    before = _fields(db_session, ws.id, "story")

    result = service.update(
        db_session, ws.id, service.parse_manifest(_studio("2", relax=[("story", [{"key": "ghost", "required": False}])])), actor_id=ws.user_id
    )

    assert _item(result, "studio-relax-story").status == "current" and _fields(db_session, ws.id, "story") == before


def test_a_fresh_install_that_carries_relax_leaves_the_types_as_the_file_declares_them(db_session, package_workspace):
    ws = package_workspace

    result = service.install(
        db_session, ws.id, service.parse_manifest(_studio("2", world_slug_required=False, relax=STUDIO_RELAX)), actor_id=ws.user_id
    )
    db_session.commit()

    assert _item(result, "studio-relax-world").status == "updated"  # story.world was declared required by the same file: the relax then loosens it
    assert _fields(db_session, ws.id)["slug"]["required"] is False and _fields(db_session, ws.id, "story")["world"]["required"] is False


def test_a_package_update_without_relax_still_only_appends_to_entry_fields(db_session, package_workspace):
    ws = package_workspace
    older = _studio("1")
    older["blueprints"].append(
        {
            "kind": "entry_fields",
            "slug": "studio-fields",
            "name": "Fields",
            "payload": {"entry_type": "world", "fields": [{"key": "mood", "label": "Mood", "type": "text"}]},
        }
    )
    _install(db_session, ws, older)
    newer = copy.deepcopy(older)
    newer["version"] = "2"
    newer["blueprints"][-1]["payload"]["fields"] = [
        {"key": "mood", "label": "Moody", "type": "text", "required": True},  # the same key, different: left as it is
        {"key": "tone", "label": "Tone", "type": "text"},
        {"key": "slug", "label": "Slug", "type": "text", "required": False},  # the very case relax exists for: a plain declaration cannot do it
    ]

    result = service.update(db_session, ws.id, service.parse_manifest(newer), actor_id=ws.user_id)
    db_session.commit()

    fields = _fields(db_session, ws.id)
    assert fields["mood"]["label"] == "Mood" and "required" not in fields["mood"] and fields["slug"]["required"] is True
    assert "tone" in fields and _item(result, "studio-fields").detail == "added tone to 'world'"
    again = service.update(db_session, ws.id, service.parse_manifest(newer), actor_id=ws.user_id)
    assert _item(again, "studio-fields").status == "exists"
