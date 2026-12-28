"""Wizards: a package's guided setups, kept as data in its manifest.

The contract under test: a wizard definition is checked on its own (known step kinds, nothing referring to a context key no earlier step
set), installs as inert data (no row of any kind is made, so it can never turn into a stray entry type), is replaced by a reinstall of the
same package and refused when another package already brings the slug, and is readable by slug.
"""

import copy

import pytest

from marvin.db.models.platform.entry_types import EntryTypes
from marvin.schemas.platform.blueprints import Blueprint
from marvin.schemas.platform.wizards import WizardRead
from marvin.services.blueprints import packages as service
from marvin.services.blueprints.apply import apply_blueprint
from marvin.services.blueprints.packages import PackageError
from marvin.services.blueprints.wizards import payload_problem
from tests._packages import _manifest, workspace  # noqa: F401  (the fixture)
from tests._routes import api_routes
from tests._wizards import WIZARD, _wizard_blueprint


def _with_wizard(slug="story-kit", wizard_slug="narrate", payload=None) -> dict:
    manifest = _manifest(slug)
    manifest["blueprints"].append(_wizard_blueprint(wizard_slug, payload))
    return manifest


# --- the definition on its own ----------------------------------------------------------------------------------------------------------


def test_a_good_wizard_has_no_problem():
    assert payload_problem(WIZARD, "narrate") is None


def _bad(mutate) -> str | None:
    payload = copy.deepcopy(WIZARD)
    mutate(payload)
    return payload_problem(payload, "narrate")


@pytest.mark.parametrize(
    ("mutate", "words"),
    [
        (lambda p: p.pop("title"), "title"),
        (lambda p: p.update(steps=[]), "at least one step"),
        (lambda p: p.update(next=[{"text": "Go", "href": "https://elsewhere.example"}]), "path in the app"),
        (lambda p: p.update(next=[{"href": "/x"}]), "needs text"),
        (lambda p: p.update(open={"entry": "input", "label": "Open"}), "no choose step sets"),
        (lambda p: p.update(open={"entry": "story"}), "{entry, label, view?}"),
        (lambda p: p["steps"][0].update(kind="sparkle"), "kind"),
        (lambda p: p["steps"][1].update(id="world"), "used twice"),
        (lambda p: p["steps"][1].update(scope={"world": "${planet}"}), "planet"),
        (lambda p: p["steps"][0].update(when={"ctx": "story", "op": "set"}), "no earlier step sets"),
        (lambda p: p["steps"][3].update(entry="series"), "entry"),
        (lambda p: p["steps"][3].update(entry="input"), "an option, not an entry"),
        (lambda p: p["steps"][3].update(mode="blob"), "mode"),
        (lambda p: p["steps"][3].update(accept=["fountain"]), "extensions"),
        (lambda p: p["steps"][2].update(options=[{"value": "a", "label": "A"}]), "two options"),
        (lambda p: p["steps"][5].update(columns=[]), "columns"),
        (lambda p: p["steps"][4].update(workflow=""), "workflow"),
        (lambda p: p["steps"][4].update(inputs={"story": "${nope}"}), "nope"),
        (lambda p: p["steps"][4].update(inputs={"story": 3}), "inputs"),
        (lambda p: p["steps"][4].update(requires={"entry": "input", "field": "screenplay"}), "an option, not an entry"),
        (lambda p: p["steps"][4].update(requires={"entry": "story", "field": "no spaces"}), "requires"),
        (lambda p: p["steps"][3].update(entry=["x"]), "must name a context key"),
        (lambda p: p["steps"][3].update(when={"ctx": {}, "op": "set"}), "no earlier step sets"),
        (lambda p: p["steps"][2].update(**{"as": "step"}), "the page uses that name"),
        (lambda p: p["steps"][2].update(**{"as": "run"}), "the page uses that name"),
        (lambda p: p["steps"][1].update(**{"as": "world"}), "already set by an earlier step"),
        (lambda p: p["steps"][8]["checks"][0].update(op="about"), "compares"),
        (lambda p: p["steps"][8]["checks"][0].update(step="nowhere"), "is not before it"),
        (lambda p: p["steps"][8]["checks"][0]["query"].update(fields={"story": "${nope}"}), "nope"),
        (lambda p: p["steps"][7].pop("parent_field"), "go together"),
        (lambda p: p["steps"][7].update(badges="status"), "badges"),
        (lambda p: p["steps"][7].update(upload={}), "upload needs"),
        (lambda p: p["steps"][7].update(audio="Voice Sample"), "audio must be a field key"),
        (lambda p: p["steps"][1].update(picture="Head Shot"), "picture must be a field key"),
        (lambda p: p["steps"][0].update(cards="yes"), "cards is true or false"),
        (lambda p: p.update(again={"label": "Another", "step": "nowhere"}), "is not a step"),
        (lambda p: p.update(again={"step": "world"}), "again is {label, step}"),
        (lambda p: p["steps"][1].update(subtitle=["build", "bad key"]), "subtitle must be a field key"),
        (lambda p: p["steps"][1].update(subtitle=["a", "b", "c", "d"]), "up to three"),
        (lambda p: p["steps"][1].update(subtitle=[]), "subtitle must be a field key"),
        (lambda p: p["steps"][1].update(marks="audio"), "marks is a list"),
        (lambda p: p["steps"][1].update(marks=[{"field": "audio"}]), "marks is a list"),
        (lambda p: p["steps"][1].update(marks=[{"field": "Bad Key", "text": "audio"}]), "marks is a list"),
        (lambda p: p["steps"][1].update(marks=[{"field": "a", "text": "x"}] * 3), "marks is a list"),
        (lambda p: p["steps"][7]["upload"].update(accept=["audio/*"]), "upload.accept"),
        (lambda p: p["steps"][7]["upload"].update(accept="sounds please"), "upload.accept"),
        (lambda p: p["steps"][7]["upload"].update(accept="audio/*,"), "upload.accept"),
        (lambda p: p["steps"][7]["generate"].update(inputs={"x": "${nope}"}), "nope"),
        (lambda p: p["steps"][7]["generate"].update(prompt={"name": "Bad Name"}), "prompt needs"),
    ],
)
def test_a_wrong_wizard_says_what_is_wrong(mutate, words):
    problem = _bad(mutate)
    assert problem is not None and words in problem


@pytest.mark.parametrize(
    "mutate",
    [
        lambda p: p["steps"][7].update(audio="voice_sample"),
        lambda p: p["steps"][1].update(picture="general_view", subtitle="build"),  # a pick drawn as tiles
        lambda p: p["steps"][0].update(cards=True),  # tiles for a type with no picture
        lambda p: p["steps"][1].update(
            marks=[{"field": "audio", "text": "audio"}, {"field": "duration_seconds", "text": "timed"}]
        ),  # a label where a field is filled
        lambda p: p.update(again={"label": "Another story", "step": "world"}),  # the button at the end that goes round once more
        lambda p: p["steps"][7]["upload"].update(accept="audio/*"),
        lambda p: p["steps"][7]["upload"].update(accept="image/png, .webp"),
        lambda p: p["steps"][7]["upload"].update(accept=".mp3,.wav,audio/x-m4a"),
    ],
)
def test_a_gallery_may_play_a_sound_and_take_an_upload_of_any_kind(mutate):
    assert _bad(mutate) is None


def test_a_setup_may_open_on_a_question_every_later_step_waits_on():
    """One front door, two ways through ("One work or several?"): each later step shows for one answer only, each branch ends in its own
    review, and going again starts back at the question."""
    one, several = ({"ctx": "how", "op": "eq", "value": v} for v in ("one", "several"))
    options = [{"value": "one", "label": "One work"}, {"value": "several", "label": "Several at once"}]
    check = {"label": "Has a medium", "query": {"entry_type": "artwork", "where": [{"field": "medium", "op": "exists"}]}, "op": "gte", "value": 1}
    payload = {
        "title": "Add artwork",
        "steps": [
            {"id": "how", "kind": "option", "title": "One work or several?", "as": "how", "options": options},
            {"id": "work", "kind": "choose", "title": "The work", "as": "work", "entry_type": "artwork", "when": one},
            {"id": "about", "kind": "form", "title": "About it", "entry": "work", "fields": ["medium"], "when": one},
            {"id": "ready", "kind": "review", "title": "Check", "checks": [{**check, "step": "about"}], "when": one},
            {
                "id": "pictures",
                "kind": "choose",
                "title": "Pictures",
                "as": "pictures",
                "multiple": True,
                "assets": {"unused": True},
                "when": several,
            },
            {"id": "next", "kind": "review", "title": "What next", "checks": [check], "when": several},
        ],
        "open": {"entry": "work", "label": "Open the work"},
        "again": {"label": "Add more", "step": "how"},
    }
    assert payload_problem(payload, "add-artwork") is None


def test_a_wizard_is_a_blueprint_kind_that_takes_no_parameters():
    Blueprint.model_validate(_wizard_blueprint())
    with pytest.raises(ValueError, match="never required"):
        Blueprint.model_validate({**_wizard_blueprint(), "required": True})
    with pytest.raises(ValueError, match="title"):
        Blueprint.model_validate(_wizard_blueprint(payload={"steps": WIZARD["steps"]}))


def test_a_wizard_only_runs_a_workflow_its_own_package_brings():
    manifest = _with_wizard()
    wizard = next(b for b in manifest["blueprints"] if b["kind"] == "wizard")
    wizard["payload"]["steps"][4]["workflow"] = "kit-mark-sold"  # a workflow in this manifest
    service.parse_manifest(manifest)
    wizard["payload"]["steps"][4]["workflow"] = "someone-elses-workflow"
    with pytest.raises(PackageError, match="does not bring"):
        service.parse_manifest(manifest)


def test_the_package_file_accepts_a_wizard_that_uses_context_references():
    manifest = service.parse_manifest(_with_wizard())
    assert [b.kind for b in manifest.blueprints].count("wizard") == 1


# --- installing -------------------------------------------------------------------------------------------------------------------------


def test_installing_keeps_a_wizard_as_data_and_makes_no_row(db_session, workspace):  # noqa: F811
    manifest = service.parse_manifest(_with_wizard())
    before = db_session.query(EntryTypes).filter_by(group_id=workspace.id).count()

    result = service.install(db_session, workspace.id, manifest, actor_id=workspace.user_id)
    db_session.commit()

    item = next(i for i in result.items if i.kind == "wizard")
    assert (item.status, item.summary) == ("created", "9 steps")
    assert db_session.query(EntryTypes).filter_by(group_id=workspace.id).count() == before + 1  # the manifest's beat type, not a wizard
    assert db_session.query(EntryTypes).filter_by(group_id=workspace.id, slug="narrate").count() == 0
    assert [w.slug for w in service.list_wizards(db_session, workspace.id)] == ["narrate"]
    assert [p.wizards for p in service.list_packages(db_session, workspace.id)] == [["narrate"]]


def test_a_preview_names_the_wizard_and_leaves_no_trace(db_session, workspace):  # noqa: F811
    result = service.preview(db_session, workspace.id, service.parse_manifest(_with_wizard()), actor_id=workspace.user_id)

    assert any(i.kind == "wizard" and i.status == "create" for i in result.items)
    assert service.list_wizards(db_session, workspace.id) == []


def test_installing_again_replaces_the_wizard_and_says_so(db_session, workspace):  # noqa: F811
    service.install(db_session, workspace.id, service.parse_manifest(_with_wizard()), actor_id=workspace.user_id)
    db_session.commit()
    shorter = copy.deepcopy(WIZARD)
    shorter["steps"] = shorter["steps"][:2]

    result = service.install(db_session, workspace.id, service.parse_manifest(_with_wizard(payload=shorter)), actor_id=workspace.user_id)
    db_session.commit()

    item = next(i for i in result.items if i.kind == "wizard")
    assert "replaces" in item.detail
    assert service.get_wizard(db_session, workspace.id, "narrate").steps == 2


def test_an_update_without_a_setup_the_package_brought_takes_it_away(db_session, workspace):  # noqa: F811
    """A setup is data in the package's stored file, so a newer file that folds two setups into one leaves only the one it lists."""
    both = _with_wizard()
    both["blueprints"].append(_wizard_blueprint("narrate-from-notes"))
    service.install(db_session, workspace.id, service.parse_manifest(both), actor_id=workspace.user_id)
    db_session.commit()
    assert service.get_wizard(db_session, workspace.id, "narrate-from-notes") is not None

    service.update(db_session, workspace.id, service.parse_manifest(_with_wizard()), preview_only=True, actor_id=workspace.user_id)
    assert service.get_wizard(db_session, workspace.id, "narrate-from-notes") is not None, "a preview takes nothing away"

    service.update(db_session, workspace.id, service.parse_manifest(_with_wizard()), actor_id=workspace.user_id)
    db_session.commit()

    assert service.get_wizard(db_session, workspace.id, "narrate-from-notes") is None
    assert service.get_wizard(db_session, workspace.id, "narrate") is not None


def test_another_package_cannot_take_a_wizard_slug(db_session, workspace):  # noqa: F811
    service.install(db_session, workspace.id, service.parse_manifest(_with_wizard()), actor_id=workspace.user_id)
    db_session.commit()
    other = service.parse_manifest(_with_wizard(slug="other-kit"))

    previewed = service.preview(db_session, workspace.id, other, actor_id=workspace.user_id)
    assert any(i.kind == "wizard" and i.status == "blocked" for i in previewed.items)
    with pytest.raises(PackageError, match="already brought by"):
        service.install(db_session, workspace.id, other, actor_id=workspace.user_id)


def test_a_wizard_is_not_applied_on_its_own(db_session, workspace):  # noqa: F811
    result = apply_blueprint(db_session, workspace.id, Blueprint.model_validate(_wizard_blueprint()))

    assert result.created is False and "with its package" in result.detail
    assert db_session.query(EntryTypes).filter_by(group_id=workspace.id, slug="narrate").count() == 0


def test_a_wizard_is_read_by_slug_with_its_steps(db_session, workspace):  # noqa: F811
    service.install(db_session, workspace.id, service.parse_manifest(_with_wizard()), actor_id=workspace.user_id)
    db_session.commit()

    found = service.get_wizard(db_session, workspace.id, "narrate")

    assert isinstance(found, WizardRead) and found.package == "story-kit" and found.name == "Narrate a story"
    assert [s["id"] for s in found.definition["steps"]][:2] == ["world", "story"]
    assert service.get_wizard(db_session, workspace.id, "missing") is None


def test_the_wizard_routes_exist_and_need_a_login(client):
    from marvin.app import app

    paths = {(tuple(sorted(r.methods - {"HEAD", "OPTIONS"})), r.path) for r in api_routes(app) if "/groups/wizards" in r.path}
    assert (("GET",), "/api/groups/wizards") in paths and (("GET",), "/api/groups/wizards/{slug}") in paths
    assert client.get("/api/groups/wizards").status_code in (401, 403)


def test_a_choose_step_may_start_a_new_one_from_a_file_and_field_keys_may_be_camel_case():
    payload = copy.deepcopy(WIZARD)
    step = payload["steps"][1]
    assert step["kind"] == "choose"
    step["create"] = {"fields": ["sellOnline", "shippingFee"], "upload": {"field": "image", "accept": "image/*"}}
    step["picture"] = "image"
    assert payload_problem(payload, "narrate") is None


@pytest.mark.parametrize(
    "upload, words",
    [({"accept": "image/*"}, "asset field"), ({"field": "9bad"}, "asset field"), ({"field": "image", "accept": "pictures"}, "accept")],
)
def test_a_create_upload_needs_the_asset_field_and_a_real_accept(upload, words):
    problem = _bad(lambda p: p["steps"][1].update(create={"upload": upload}))
    assert words in (problem or "")


BUTTON = {"entry_type": "story-note", "label": "Narrate", "key": "story", "step": "how", "also": {"world": "world"}}


def test_a_wizard_may_put_a_button_on_an_entry_type():
    payload = copy.deepcopy(WIZARD)
    payload["button"] = copy.deepcopy(BUTTON)
    assert payload_problem(payload, "narrate") is None


@pytest.mark.parametrize(
    ("change", "words"),
    [
        ({"label": " "}, "button is"),
        ({"entry_type": "Not A Slug"}, "entry type's slug"),
        ({"key": "nope"}, "not a key a choose step sets"),
        ({"step": "missing"}, "not a step"),
        ({"also": {"story": "story"}}, "button.also"),
        ({"also": {"nope": "story"}}, "button.also"),
        ({"also": {"world": "bad key"}}, "button.also"),
    ],
)
def test_a_wrong_button_says_what_is_wrong(change, words):
    payload = copy.deepcopy(WIZARD)
    payload["button"] = {**BUTTON, **change}
    assert words in (payload_problem(payload, "narrate") or "")


UNSET_ID = {"field": "metadata.elevenlabs.voice_id", "op": "unset"}


@pytest.mark.parametrize(
    "when",
    [
        [UNSET_ID],
        [{"field": "metadata.a.b.c", "op": "set"}],
        [{"field": "engine", "op": "eq", "value": "local"}],
        [{"field": "engine", "op": "neq", "value": ""}, UNSET_ID],
        [UNSET_ID, UNSET_ID, UNSET_ID],
        None,
    ],
)
def test_a_button_may_say_which_entries_it_shows_on(when):
    payload = copy.deepcopy(WIZARD)
    payload["button"] = {**BUTTON, "when": when}
    assert payload_problem(payload, "narrate") is None


@pytest.mark.parametrize(
    "when",
    [
        [],
        {"field": "engine", "op": "set"},
        [UNSET_ID] * 4,
        ["engine"],
        [{"field": "engine", "op": "contains", "value": "x"}],
        [{"field": "engine", "op": "eq"}],  # eq needs a value
        [{"field": "engine", "op": "set", "value": "x"}],  # set takes none
        [{"field": "metadata.", "op": "set"}],
        [{"field": "metadata.a b", "op": "set"}],
        [{"field": "data.engine", "op": "set"}],
        [{"field": "bad key", "op": "set"}],
        [{"op": "set"}],
    ],
)
def test_a_wrong_button_condition_says_what_it_takes(when):
    payload = copy.deepcopy(WIZARD)
    payload["button"] = {**BUTTON, "when": when}
    assert "button.when" in (payload_problem(payload, "narrate") or "")


def test_the_condition_reaches_the_api_with_the_button(db_session, workspace):  # noqa: F811
    payload = copy.deepcopy(WIZARD)
    payload["button"] = {**BUTTON, "when": [UNSET_ID]}
    service.install(db_session, workspace.id, service.parse_manifest(_with_wizard(payload=payload)), actor_id=workspace.user_id)
    db_session.commit()

    [here] = service.list_wizards(db_session, workspace.id, "story-note")

    assert [(c.field, c.op, c.value) for c in here.button.when] == [("metadata.elevenlabs.voice_id", "unset", None)]
    assert here.model_dump(by_alias=True)["button"]["when"] == [{"field": "metadata.elevenlabs.voice_id", "op": "unset", "value": None}]


def test_a_button_without_a_condition_has_an_empty_list(db_session, workspace):  # noqa: F811
    payload = copy.deepcopy(WIZARD)
    payload["button"] = copy.deepcopy(BUTTON)
    service.install(db_session, workspace.id, service.parse_manifest(_with_wizard(payload=payload)), actor_id=workspace.user_id)
    db_session.commit()

    [here] = service.list_wizards(db_session, workspace.id, "story-note")

    assert here.button.when == []


def test_the_wizards_of_an_entry_type_are_those_with_a_button_on_it(db_session, workspace):  # noqa: F811
    payload = copy.deepcopy(WIZARD)
    payload["button"] = copy.deepcopy(BUTTON)
    service.install(db_session, workspace.id, service.parse_manifest(_with_wizard(payload=payload)), actor_id=workspace.user_id)
    db_session.commit()

    here = service.list_wizards(db_session, workspace.id, "story-note")

    assert [w.slug for w in here] == ["narrate"] and here[0].button.key == "story" and here[0].button.also == {"world": "world"}
    assert service.list_wizards(db_session, workspace.id, "beat") == []
    assert [w.slug for w in service.list_wizards(db_session, workspace.id)] == ["narrate"]


SECOND_BUTTON = {"entry_type": "beat", "label": "Narrate beat", "key": "story"}


def test_a_wizard_may_put_a_button_on_several_types_of_entry():
    payload = copy.deepcopy(WIZARD)
    payload["button"] = [copy.deepcopy(BUTTON), copy.deepcopy(SECOND_BUTTON)]
    assert payload_problem(payload, "narrate") is None


@pytest.mark.parametrize(
    ("buttons", "words"),
    [
        ([], "list of 1 to 3"),
        ([BUTTON] * 4, "list of 1 to 3"),
        ([BUTTON, BUTTON], "same type"),
        ([BUTTON, None], "list of 1 to 3"),
        ([BUTTON, {**SECOND_BUTTON, "key": "nope"}], "not a key a choose step sets"),
    ],
)
def test_a_wrong_list_of_buttons_says_what_is_wrong(buttons, words):
    payload = copy.deepcopy(WIZARD)
    payload["button"] = copy.deepcopy(buttons)
    assert words in (payload_problem(payload, "narrate") or "")


def test_each_type_of_entry_gets_its_own_button_from_a_wizard_that_has_several(db_session, workspace):  # noqa: F811
    payload = copy.deepcopy(WIZARD)
    payload["button"] = [copy.deepcopy(BUTTON), copy.deepcopy(SECOND_BUTTON)]
    service.install(db_session, workspace.id, service.parse_manifest(_with_wizard(payload=payload)), actor_id=workspace.user_id)
    db_session.commit()

    assert service.list_wizards(db_session, workspace.id, "story-note")[0].button.label == "Narrate"
    assert service.list_wizards(db_session, workspace.id, "beat")[0].button.label == "Narrate beat"
    every = service.list_wizards(db_session, workspace.id)[0]
    assert [b.entry_type for b in every.buttons] == ["story-note", "beat"] and every.button.entry_type == "story-note"


def _takes_wizard(**gallery) -> dict:
    step = {
        "id": "takes",
        "kind": "gallery",
        "title": "Takes",
        "entry_type": "take",
        "parent_field": "line",
        "parent": "line",
        "audio": "audio",
        "upload": {"field": "audio", "accept": "audio/*", "seconds": "duration_seconds"},
        "layout": "list",
        "name": {"from": "line", "noun": "take"},
        "highlight": {"field": "status", "value": "in_use", "label": "In use"},
        "added": "Saved as the line's take.",
        "show": {"entry": "line", "fields": ["speaker", "text", "direction"]},
        **gallery,
    }
    return {
        "title": "Takes",
        "steps": [
            {"id": "line", "kind": "choose", "title": "Line", "as": "line", "entry_type": "speech-line"},
            step,
        ],
    }


def test_a_gallery_may_list_takes_name_them_after_a_line_and_measure_an_upload():
    assert payload_problem(_takes_wizard(), "takes") is None


@pytest.mark.parametrize(
    ("change", "words"),
    [
        ({"layout": "grid"}, "layout"),
        ({"trash": "yes"}, "trash is"),
        ({"sort": "newest"}, "sort is"),
        ({"card_actions": []}, "card_actions"),
        ({"card_actions": [{"label": " ", "set": {"status": "x"}}]}, "needs a label"),
        ({"card_actions": [{"label": "x", "set": {}}]}, "set maps"),
        ({"card_actions": [{"label": "x", "set": {"status": [1]}}]}, "set maps"),
        ({"card_actions": [{"label": "x", "set": {"status": "x"}, "when": {"field": "status", "op": "gt", "value": "a"}}]}, "when is"),
        ({"card_actions": [{"label": "x", "set": {"status": "x"}, "file": {"accept": "audio/*"}}]}, "card action's file needs the asset field"),
        ({"card_actions": [{"label": "x", "set": {"status": "x"}, "file": {"field": "audio", "accept": "no"}}]}, "card action's file.accept"),
        (
            {"card_actions": [{"label": "x", "set": {"status": "x"}, "file": {"field": "audio", "assets": "yes"}}]},
            "card action's file.assets is true or false",
        ),
        ({"name": {"from": "nope", "noun": "take"}}, "name is"),
        ({"name": {"from": "line", "noun": " "}}, "name is"),
        ({"name": {"from": "line", "noun": "take", "placeholder": " "}}, "name.placeholder"),
        ({"highlight": {"field": "status"}}, "highlight"),
        ({"added": " "}, "added"),
        ({"upload": {"field": "audio", "seconds": "bad key"}}, "seconds"),
        ({"show": {"entry": "nope", "fields": ["text"]}}, "show needs entry"),
        ({"show": {"entry": "line", "fields": []}}, "show.fields"),
        ({"show": {"entry": "line", "fields": [f"f{i}" for i in range(9)]}}, "show.fields"),
        ({"show": {"entry": "line", "fields": ["text"], "empty": " "}}, "show.empty"),
        ({"show": {"entry": "line", "fields": ["text"], "empty": {"speaker": "Nobody"}}}, "show.empty"),
        ({"show": {"entry": "line", "fields": ["text"], "empty": {"text": "x" * 81}}}, "show.empty"),
        ({"show": {"entry": "line", "fields": ["text"], "empty": {}}}, "show.empty"),
    ],
)
def test_a_wrong_takes_gallery_says_what_is_wrong(change, words):
    assert words in (payload_problem(_takes_wizard(**change), "takes") or "")


@pytest.mark.parametrize("empty", ["Not set yet", {"direction": "No direction: read it plainly"}])
def test_a_show_card_may_say_what_an_empty_field_means(empty):
    show = {"entry": "line", "fields": ["speaker", "text", "direction"], "empty": empty}
    assert payload_problem(_takes_wizard(show=show), "takes") is None


_CAST = {"referenced_by": {"entry_type": "cast-member", "field": "actor", "scope": {"story": "${line}"}}, "label": "Cast as", "label_field": "role"}


def test_a_gallery_may_highlight_the_cards_another_type_points_at():
    assert payload_problem(_takes_wizard(highlight=_CAST), "takes") is None
    plain = {"referenced_by": {"entry_type": "cast-member", "field": "actor"}, "label": "Cast"}
    assert payload_problem(_takes_wizard(highlight=plain), "takes") is None


@pytest.mark.parametrize(
    ("change", "words"),
    [
        ({"label": " "}, "highlight needs a label"),
        ({"field": "status", "value": "x"}, "not both"),
        ({"referenced_by": {"entry_type": "Cast Member", "field": "actor"}}, "referenced_by is {entry_type, field"),
        ({"referenced_by": {"entry_type": "cast-member"}}, "referenced_by is {entry_type, field"),
        ({"referenced_by": {"entry_type": "cast-member", "field": "actor", "where": {}}}, "not where"),
        ({"referenced_by": {"entry_type": "cast-member", "field": "actor", "scope": ["story"]}}, "scope maps field keys"),
        ({"referenced_by": {"entry_type": "cast-member", "field": "actor", "scope": {"story": "${nope}"}}}, "uses ${nope}"),
        ({"label_field": "bad key"}, "label_field"),
    ],
)
def test_a_wrong_highlight_by_reference_says_what_is_wrong(change, words):
    assert words in (payload_problem(_takes_wizard(highlight={**_CAST, **change}), "takes") or "")


def test_a_highlight_by_its_own_field_takes_no_label_field():
    assert "highlight is {field, value, label}" in (
        payload_problem(_takes_wizard(highlight={"field": "status", "value": "in_use", "label": "In use", "label_field": "x"}), "takes") or ""
    )


def test_a_card_action_may_ask_for_a_file_and_an_add_form_may_offer_the_workspaces_assets():
    action = {"label": "Use my file", "set": {"status": "approved"}, "file": {"field": "audio", "accept": "audio/*", "assets": True}}
    assert payload_problem(_takes_wizard(card_actions=[action]), "takes") is None
    assert payload_problem(_takes_wizard(card_actions=[action] * 4), "takes") is None  # up to four buttons on a card
    assert "1 to 4 buttons" in (payload_problem(_takes_wizard(card_actions=[action] * 5), "takes") or "")
    assert payload_problem(_takes_wizard(add={"fields": ["text"], "file": {"field": "audio", "accept": "audio/*", "assets": True}}), "takes") is None
    assert "assets is true or false" in (
        payload_problem(_takes_wizard(add={"fields": ["text"], "file": {"field": "audio", "assets": 1}}), "takes") or ""
    )


def test_an_add_button_may_skip_the_forms_required_fields():
    own = {"label": "Save my own", "file": "required", "skip_required": True}
    assert payload_problem(_takes_wizard(add={"fields": ["text"], "buttons": [own]}), "takes") is None
    assert "skip_required is true or false" in (
        payload_problem(_takes_wizard(add={"fields": ["text"], "buttons": [{**own, "skip_required": "yes"}]}), "takes") or ""
    )


def _add_wizard(**add) -> dict:
    return _takes_wizard(
        add={
            "open": True,
            "title": "Add a take",
            "fields": ["spoken"],
            "prefill": {"spoken": "line.text"},
            "file": {"field": "audio", "accept": "audio/*", "seconds": "duration_seconds"},
            "buttons": [
                {"label": "Save my take", "file": "required", "data": {"source": "recorded"}},
                {"label": "Make one", "file": "none", "data": {"status": "queued"}},
            ],
            **add,
        },
        approve=["make-take", "remake-take"],
    )


def test_a_gallery_add_form_may_open_prefill_take_a_file_and_offer_buttons():
    assert payload_problem(_add_wizard(), "takes") is None


def test_an_add_forms_file_box_and_name_box_may_say_what_they_mean():
    wizard = _add_wizard(
        file={"field": "audio", "accept": "audio/*", "label": "Screen test", "help": "The actor dressed as the character.", "hint": "One picture."}
    )
    wizard["steps"][1]["name"] = {"from": "line", "noun": "casting", "placeholder": "Leave empty to name it after the role"}
    assert payload_problem(wizard, "takes") is None


def test_the_recorder_may_be_told_which_of_the_forms_fields_to_show_to_read_from():
    wizard = _add_wizard(fields=["spoken", "direction"], file={"field": "audio", "accept": "audio/*", "script": ["spoken", "direction"]})
    assert payload_problem(wizard, "takes") is None


@pytest.mark.parametrize(
    ("script", "words"),
    [
        ("spoken", "add.file.script is 1 to 3"),
        ([], "add.file.script is 1 to 3"),
        (["spoken", "spoken"], "add.file.script is 1 to 3"),
        (["a", "b", "c", "d"], "add.file.script is 1 to 3"),
        (["Bad Key"], "add.file.script is 1 to 3"),
        (["nope"], "which the form does not have"),
    ],
)
def test_a_wrong_script_says_what_is_wrong(script, words):
    wizard = _add_wizard(fields=["spoken", "direction", "a", "b", "c", "d"], file={"field": "audio", "script": script})
    assert words in (payload_problem(wizard, "takes") or "")


@pytest.mark.parametrize(
    ("change", "words"),
    [
        ({"open": "yes"}, "add.open"),
        ({"title": " "}, "add.title"),
        ({"prefill": {"spoken": "nope.text"}}, "add.prefill"),
        ({"prefill": {"spoken": "text"}}, "add.prefill"),
        ({"prefill": {"spoken": "line.text|nope.text"}}, "add.prefill"),
        ({"prefill": {"bad key": "line.text"}}, "add.prefill"),
        ({"file": {"accept": "audio/*"}}, "add.file"),
        ({"file": {"field": "audio", "label": " "}}, "add.file.label"),
        ({"file": {"field": "audio", "help": "x" * 301}}, "add.file.help"),
        ({"file": {"field": "audio", "hint": 3}}, "add.file.hint"),
        ({"buttons": []}, "add.buttons"),
        ({"buttons": [{"label": ""}]}, "needs a label"),
        ({"buttons": [{"label": "x", "data": {"a": [1]}}]}, "data maps"),
        ({"buttons": [{"label": "x", "file": "maybe"}]}, "required or none"),
    ],
)
def test_a_wrong_add_form_says_what_is_wrong(change, words):
    assert words in (payload_problem(_add_wizard(**change), "takes") or "")


def test_approve_may_name_up_to_six_workflows():
    payload = _add_wizard()
    payload["steps"][1]["approve"] = ["a", "b", "c", "d", "e", "f"]
    assert payload_problem(payload, "takes") is None


@pytest.mark.parametrize("approve", [[], "make-take", ["Not A Slug"], ["a", "b", "c", "d", "e", "f", "g"]])
def test_approve_is_a_short_list_of_workflow_slugs(approve):
    payload = _add_wizard()
    payload["steps"][1]["approve"] = approve
    assert "approve is a list" in (payload_problem(payload, "takes") or "")


def test_a_run_step_may_name_the_choice_that_runs_it_again():
    payload = copy.deepcopy(WIZARD)
    payload["steps"][4]["redo"] = "Redo"
    assert payload_problem(payload, "narrate") is None


@pytest.mark.parametrize("redo", ["", " ", 3, "x" * 41])
def test_a_wrong_redo_says_what_it_is(redo):
    assert "redo is the label" in (_bad(lambda p: p["steps"][4].update(redo=redo)) or "")


def test_a_gallerys_generate_has_no_redo_of_its_own():
    assert "redo is the label" in (_bad(lambda p: p["steps"][7]["generate"].update(redo="Redo")) or "")


def test_a_gallery_may_name_the_statuses_that_mean_a_card_is_being_made():
    payload = _add_wizard()
    payload["steps"][1]["working"] = {"queued": "Starting: it asks you here first…", "redo": "Making it again in two minutes…"}
    assert payload_problem(payload, "takes") is None


@pytest.mark.parametrize(
    "working",
    [{}, ["queued"], {"Not A Status": "x"}, {"queued": " "}, {"queued": 3}, {"queued": "x" * 161}, {f"s{n}": "x" for n in range(7)}],
)
def test_a_wrong_working_says_what_it_is(working):
    payload = _add_wizard()
    payload["steps"][1]["working"] = working
    assert "working maps up to 6 status values" in (payload_problem(payload, "takes") or "")


def test_a_wizard_only_shows_approvals_of_workflows_its_own_package_brings():
    manifest = _with_wizard()
    wizard = next(b for b in manifest["blueprints"] if b["kind"] == "wizard")
    wizard["payload"]["steps"][4]["approve"] = ["someone-elses-workflow"]
    with pytest.raises(PackageError, match="shows approvals of"):
        service.parse_manifest(manifest)


def test_a_gallery_may_keep_only_the_cards_that_meet_a_where():
    kind = {"field": "kind", "op": "eq", "value": "ambience"}
    assert payload_problem(_takes_wizard(where=[kind]), "takes") is None
    assert payload_problem(_takes_wizard(where=[kind, {"field": "line", "op": "eq", "value": "${line}"}]), "takes") is None


@pytest.mark.parametrize(
    ("where", "words"),
    [
        ([], "where is a list of 1 to 6 conditions"),
        ({"field": "kind"}, "where is a list of 1 to 6 conditions"),
        ([{"field": "Not A Key", "op": "eq", "value": "x"}], "on a field key"),
        ([{"field": "kind", "op": "like", "value": "x"}], "op is one of"),
        ([{"field": "kind", "op": "eq", "value": "${nope}"}], "nope"),
    ],
)
def test_a_wrong_gallery_where_says_what_is_wrong(where, words):
    assert words in (payload_problem(_takes_wizard(where=where), "takes") or "")


def test_a_gallery_may_offer_to_trash_what_it_lists():
    assert payload_problem(_takes_wizard(trash=True), "takes") is None


def test_a_choose_step_may_sort_naturally():
    payload = copy.deepcopy(WIZARD)
    payload["steps"][1]["sort"] = "natural"
    assert payload_problem(payload, "narrate") is None
    payload["steps"][1]["sort"] = "newest"
    assert "sort is natural" in (payload_problem(payload, "narrate") or "")


@pytest.mark.parametrize(
    "sort",
    [
        {"by": "created_at"},
        {"by": "number"},
        {"by": "order", "direction": "desc"},
        {"by": "title", "direction": "asc"},
        {"by": "beat", "then": "order"},
        {"by": "line", "then": "created_at", "direction": "asc"},
    ],
)
def test_a_pick_a_list_and_a_gallery_may_name_their_own_order(sort):
    assert payload_problem(_beats_wizard(sort=sort), "beats") is None  # a pick: beats by number
    listed = _beats_wizard()
    listed["steps"][2]["sort"] = sort  # a list with a parent: lines by their order
    assert payload_problem(listed, "beats") is None
    assert payload_problem(_takes_wizard(sort=sort), "takes") is None  # a gallery


@pytest.mark.parametrize(
    "sort",
    [
        "newest",
        {"by": "Not A Key"},
        {"by": ""},
        {"by": "number", "direction": "up"},
        {"by": "created_at", "then": "order"},
        {"by": "beat", "then": "title"},
        {"by": "beat", "then": "Not A Key"},
        {"by": "title", "then": "created_at"},
        {"by": "created_at", "then": "updated_at"},
        {"direction": "asc"},
        ["number"],
    ],
)
def test_a_wrong_own_order_says_what_it_may_be(sort):
    for payload, slug in ((_beats_wizard(sort=sort), "beats"), (_takes_wizard(sort=sort), "takes")):
        assert "sort is natural" in (payload_problem(payload, slug) or ""), (sort, slug)
    listed = _beats_wizard()
    listed["steps"][2]["sort"] = sort
    assert "sort is natural" in (payload_problem(listed, "beats") or "")


def test_a_gallery_card_may_carry_actions_that_set_fields_and_sorts_naturally():
    good = [{"label": "Use this one", "set": {"status": "in_use"}, "when": {"field": "status", "op": "neq", "value": "in_use"}}]
    assert payload_problem(_takes_wizard(card_actions=good, sort="natural"), "takes") is None


def test_an_option_step_may_be_optional_and_says_so_with_true_or_false():
    payload = copy.deepcopy(WIZARD)
    option = next(s for s in payload["steps"] if s["kind"] == "option")
    option["optional"] = True
    assert payload_problem(payload, "narrate") is None
    option["optional"] = "yes"
    assert "optional is true or false" in (payload_problem(payload, "narrate") or "")


@pytest.mark.parametrize("subtitle", ["build", ["text"], ["text", "status"], ["a", "b", "c"]])
def test_a_choose_or_gallery_step_may_show_one_field_or_up_to_three_under_each_title(subtitle):
    assert _bad(lambda p: p["steps"][1].update(subtitle=subtitle)) is None
    assert _bad(lambda p: p["steps"][7].update(subtitle=subtitle)) is None  # the gallery


# --- an empty step says why, and where to go -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("at", [1, 4, 5, 7])  # a choose, a run, a list and a gallery
def test_any_step_may_say_what_it_shows_when_empty_and_where_that_points(at):
    assert _bad(lambda p: p["steps"][at].update(empty="Nothing here yet.", empty_next={"step": "world"})) is None
    assert _bad(lambda p: p["steps"][at].update(empty_next={"step": "world", "text": "Pick another world"})) is None
    assert _bad(lambda p: p["steps"][at].update(empty_next={"text": "Open the casting call", "href": "/workspace/setups/casting-call"})) is None


@pytest.mark.parametrize(
    ("settings", "words"),
    [
        ({"empty": ""}, "empty is the line"),
        ({"empty": ["no"]}, "empty is the line"),
        ({"empty": "x" * 301}, "at most 300"),
        ({"empty_next": "world"}, "empty_next is where an empty step points"),
        ({"empty_next": {}}, "empty_next is where an empty step points"),
        ({"empty_next": {"step": "world", "href": "/workspace"}}, "empty_next is where an empty step points"),
        ({"empty_next": {"step": "ready"}}, "which is not before it"),
        ({"empty_next": {"step": ["world"]}}, "which is not before it"),
        ({"empty_next": {"step": "world", "text": ""}}, "empty_next.text"),
        ({"empty_next": {"href": "/workspace/setups/casting-call"}}, "empty_next.text"),
        ({"empty_next": {"text": "x" * 81, "href": "/workspace"}}, "empty_next.text"),
        ({"empty_next": {"text": "Elsewhere", "href": "https://example.com/"}}, "a path in the app"),
        ({"empty_next": {"text": "Elsewhere", "href": "//example.com/"}}, "a path in the app"),
    ],
)
def test_a_wrong_empty_line_or_link_says_what_is_wrong(settings, words):
    for at in (1, 4):  # the same on a choose and on a run
        problem = _bad(lambda p, at=at: p["steps"][at].update(**settings))
        assert problem is not None and words in problem


# --- a step points at a step of another setup, and the way back ------------------------------------------------------------------------

_SEE = {"label": "Make or upload music and ambience", "setup": "sounds-for-a-story", "step": "music", "text": "Then come back here."}


@pytest.mark.parametrize("at", [1, 4, 5, 7, 8])  # a choose (its own choice), a run, a list, a gallery, a review
def test_any_step_may_point_at_a_step_of_another_setup_carrying_its_choices(at):
    carry = {"story": "story", "world": "story.world", "place": "world"}
    assert _bad(lambda p: p["steps"][at].update(see_also=[{**_SEE, "carry": carry}])) is None
    assert _bad(lambda p: p["steps"][at].update(see_also=[{"label": "Cast it", "setup": "casting-call"}] * 3)) is None


@pytest.mark.parametrize(
    ("at", "see_also", "words"),
    [
        (4, [], "see_also is a list of 1 to 3"),
        (4, [_SEE] * 4, "see_also is a list of 1 to 3"),
        (4, {"label": "x", "setup": "y"}, "see_also is a list"),
        (4, ["casting-call"], "not {label"),
        (4, [{**_SEE, "href": "https://example.com"}], "unknown keys href"),
        (4, [{**_SEE, "label": " "}], "see_also.label"),
        (4, [{**_SEE, "label": "x" * 81}], "see_also.label"),
        (4, [{**_SEE, "setup": "Sounds For A Story"}], "see_also.setup"),
        (4, [{**_SEE, "setup": "/workspace/setups/x"}], "see_also.setup"),
        (4, [{**_SEE, "step": "Bad Step"}], "see_also.step"),
        (4, [{**_SEE, "text": ""}], "see_also.text"),
        (4, [{**_SEE, "carry": []}], "see_also.carry is"),
        (4, [{**_SEE, "carry": {"Story": "story"}}], "not a choice name"),
        (4, [{**_SEE, "carry": {"back": "story"}}], "not a choice name"),
        (4, [{**_SEE, "carry": {"story": "nope"}}], "names no choice"),
        (4, [{**_SEE, "carry": {"story": ["story"]}}], "names no choice"),
        (4, [{**_SEE, "carry": {"world": "nope.world"}}], "key.field"),
        (4, [{**_SEE, "carry": {"world": "story.bad field"}}], "key.field"),
        (0, [{**_SEE, "carry": {"story": "story"}}], "names no choice"),  # the world pick: no story is chosen yet
    ],
)
def test_a_wrong_link_to_another_setup_says_what_is_wrong(at, see_also, words):
    problem = _bad(lambda p: p["steps"][at].update(see_also=see_also))
    assert problem is not None and words in problem


@pytest.mark.parametrize("at", [1, 4, 5, 7])  # a choose, a run, a list, a gallery
def test_an_empty_step_may_point_at_a_step_of_another_setup_carrying_its_choices(at):
    link = {"text": "Bring the Fountain in", "setup": "narrate-a-story", "step": "details", "carry": {"story": "story", "world": "story.world"}}
    assert _bad(lambda p: p["steps"][at].update(empty_next=link)) is None
    assert _bad(lambda p: p["steps"][at].update(empty_next={"text": "Open call", "setup": "open-call"})) is None


@pytest.mark.parametrize(
    ("link", "words"),
    [
        ({"setup": "open-call"}, "empty_next.text"),
        ({"text": "x" * 81, "setup": "open-call"}, "empty_next.text"),
        ({"text": "Open call", "setup": "Open Call"}, "empty_next.setup"),
        ({"text": "Open call", "setup": "open-call", "step": "Bad Step"}, "empty_next.step"),
        ({"text": "Open call", "setup": "open-call", "href": "/workspace"}, "unknown keys href"),
        ({"text": "Open call", "setup": "open-call", "carry": {"story": "nope"}}, "names no choice"),
        ({"text": "Open call", "setup": "open-call", "carry": {"back": "story"}}, "not a choice name"),
    ],
)
def test_a_wrong_empty_link_to_another_setup_says_what_is_wrong(link, words):
    problem = _bad(lambda p: p["steps"][4].update(empty_next=link))
    assert problem is not None and words in problem


def test_a_next_line_may_open_another_setup_with_the_choices():
    line = {"text": "Cast the roles: Casting call", "setup": "casting-call", "step": "roles", "carry": {"world": "world", "story": "story"}}
    assert _bad(lambda p: p.update(next=[{"text": "Read the beats."}, line])) is None
    assert "names no choice" in (_bad(lambda p: p.update(next=[{**line, "carry": {"story": "nope"}}])) or "")
    assert "a next line.setup" in (_bad(lambda p: p.update(next=[{**line, "setup": "/workspace/setups/x"}])) or "")
    assert "unknown keys href" in (_bad(lambda p: p.update(next=[{**line, "href": "/x"}])) or "")


def test_back_is_the_pages_own_and_never_a_choice():
    assert "back" in (_bad(lambda p: p["steps"][0].update({"as": "back"})) or "")


# --- a paid action says so ---------------------------------------------------------------------------------------------------------------

PAID = {"service": "ElevenLabs", "cost": "About 2 cents a line.", "sends": ["text", "direction"], "needs": ["direction"]}
CARD = {"label": "Make this one", "set": {"status": "queued"}}
ADD = {"fields": ["text", "direction"], "buttons": [{"label": "Save my take"}, {"label": "Make with ElevenLabs", "paid": PAID}]}


def test_a_run_a_generate_a_card_action_and_an_add_button_may_say_they_are_paid():
    assert _bad(_run_with(paid=True)) is None
    assert _bad(_run_with(paid=False)) is None
    assert _bad(_run_with(paid={"service": "OpenAI", "cost": "A few cents a picture."})) is None
    assert _bad(_run_with(paid={**PAID, "entry": "story"})) is None  # the chosen entry whose fields are sent
    assert _bad(lambda p: p["steps"][7].update(generate={"workflow": "make-voices", "inputs": {}, "paid": {**PAID, "entry": "story"}})) is None
    assert _bad(lambda p: p["steps"][7].update(card_actions=[{**CARD, "paid": PAID}])) is None  # the card's own fields
    assert _bad(lambda p: p["steps"][7].update(add=ADD)) is None  # the form's


@pytest.mark.parametrize(
    ("paid", "words"),
    [
        ("yes", "paid is true, or"),
        ({"price": "2 cents"}, "paid is true, or"),
        ({"service": ""}, "paid.service"),
        ({"service": "x" * 41}, "paid.service"),
        ({"cost": "x" * 121}, "paid.cost"),
        ({"entry": "story", "sends": []}, "paid.sends must be a non-empty list of field keys"),
        ({"entry": "story", "sends": ["no spaces"]}, "paid.sends"),
        ({"entry": "story", "sends": [f"f{n}" for n in range(7)]}, "at most 6"),
        ({"entry": "story", "sends": ["text"], "needs": ["direction"]}, "paid.needs lists the fields of sends"),
        ({"entry": "story", "sends": ["text"], "needs": []}, "paid.needs"),
        ({"sends": ["text"]}, "paid.entry and paid.sends go together"),
        ({"entry": "story"}, "paid.entry and paid.sends go together"),
        ({"entry": "input", "sends": ["text"]}, "an option, not an entry"),
        ({"entry": "nobody", "sends": ["text"]}, "which no earlier step sets"),
    ],
)
def test_a_wrong_paid_on_a_run_says_what_is_wrong(paid, words):
    problem = _bad(_run_with(paid=paid))
    assert problem is not None and words in problem
    problem = _bad(lambda p: p["steps"][7].update(generate={"workflow": "make-voices", "inputs": {}, "paid": paid}))
    assert problem is not None and words in problem and "generate" in problem


def test_a_card_action_or_an_add_button_sends_its_own_fields_not_a_chosen_entrys():
    card = _bad(lambda p: p["steps"][7].update(card_actions=[{**CARD, "paid": {**PAID, "entry": "story"}}]))
    assert card is not None and "a card action's paid.entry is for a run" in card
    button = _bad(lambda p: p["steps"][7].update(add={**ADD, "buttons": [{"label": "Make it", "paid": {**PAID, "entry": "story"}}]}))
    assert button is not None and "a button's paid.entry is for a run" in button
    stranger = _bad(lambda p: p["steps"][7].update(add={**ADD, "fields": ["text"]}))
    assert stranger is not None and "names direction, which the form does not have" in stranger
    with_file = {**CARD, "paid": True, "file": {"field": "audio", "accept": "audio/*"}}
    filed = _bad(lambda p: p["steps"][7].update(card_actions=[with_file]))
    assert filed is not None and "takes a file is not paid" in filed


# --- a run step says what it will act on, and what came of it -------------------------------------------------------------------------

RUN_LIST = {
    "button": "Make these ${count} sounds",
    "audio": "audio",
    "badges": ["kind", "status"],
    "subtitle": "prompt",
    "empty": "No sound is waiting to be made.",
    "left_out": [
        {"label": "music", "where": [{"field": "kind", "op": "eq", "value": "music"}]},
        {"label": "already have a file", "where": [{"field": "audio", "op": "exists"}, {"field": "status", "op": "in", "value": ["draft"]}]},
    ],
    "report": {"entry": "story", "field": "fountain_check", "label": "What the check found"},
}


def _run_with(**settings):
    return lambda p: p["steps"][4].update(**settings)


def test_a_run_step_may_list_what_it_will_act_on_count_it_say_why_some_are_left_out_and_show_a_report():
    assert _bad(_run_with(**RUN_LIST)) is None


@pytest.mark.parametrize(
    ("settings", "words"),
    [
        ({"button": "Make ${story} sounds"}, "button may only use ${count}"),
        ({"audio": "Audio file"}, "audio must be a field key"),
        ({"badges": ["kind", "status", "source"]}, "badges"),
        ({"subtitle": ["bad key"]}, "subtitle must be a field key"),
        ({"left_out": []}, "left_out is a list of 1 to 4"),
        ({"left_out": [{"label": "music", "where": []}]}, "where"),
        ({"left_out": [{"where": [{"field": "kind", "op": "eq", "value": "music"}]}]}, "label"),
        ({"left_out": [{"label": "music", "where": [{"field": "kind", "op": "sparkle", "value": "music"}]}]}, "op"),
        ({"left_out": [{"label": "music", "where": [{"field": "story", "op": "eq", "value": "${story}"}]}]}, "no ${"),
        ({"left_out": [{"label": "x", "where": [{"field": "kind", "op": "eq"}]}] * 5}, "1 to 4"),
        ({"report": {"entry": "input", "field": "fountain_check"}}, "an option, not an entry"),
        ({"report": {"entry": "story", "field": "Fountain check"}}, "report"),
        ({"report": {"entry": "story", "field": "fountain_check", "label": ""}}, "report.label"),
    ],
)
def test_a_wrong_run_list_says_what_is_wrong(settings, words):
    problem = _bad(_run_with(**settings))
    assert problem is not None and words in problem, problem


def test_only_a_run_step_counts_what_it_lists():
    """A gallery's generate button runs a workflow too, but lists nothing: its button cannot count."""
    assert "${count}" in (_bad(lambda p: p["steps"][7]["generate"].update(button="Make ${count}")) or "")


# --- a multi-select step ----------------------------------------------------------------------------------------------------------------

PICTURES = {
    "title": "Add artwork from pictures",
    "steps": [
        {"id": "world", "kind": "choose", "title": "World", "as": "world", "entry_type": "world"},
        {
            "id": "pictures",
            "kind": "choose",
            "title": "Pictures",
            "as": "pictures",
            "multiple": True,
            "assets": {"asset_type": "image", "unused": True},
        },  # noqa: E501
        {
            "id": "actors",
            "kind": "choose",
            "title": "Look through the troupe",
            "as": "shortlist",
            "multiple": True,
            "optional": True,
            "entry_type": "actor",
            "scope": {"world": "${world}"},
            "picture": "general_view",
            "subtitle": "build",
        },
        {"id": "make", "kind": "run", "title": "Make", "workflow": "kit-mark-sold", "inputs": {"pictures": "${pictures}"}, "selection": "pictures"},
        {
            "id": "done",
            "kind": "review",
            "title": "Done",
            "selection": "shortlist",
            "checks": [{"label": "Made", "query": {"entry_type": "artwork", "entries": "${shortlist}"}, "op": "gte", "value": 1}],
        },
    ],
}


FORM = {"id": "f", "kind": "form", "title": "F", "entry": "world", "fields": ["build"]}
CHOOSE = {"id": "c", "kind": "choose", "title": "C", "as": "c", "entry_type": "x"}
LIST = {"id": "l", "kind": "list", "title": "L", "entry_type": "x", "parent": "world", "parent_field": "a", "columns": ["a"]}


def test_a_choose_step_may_pick_several_entries_or_assets_and_later_steps_use_the_list():
    assert payload_problem(copy.deepcopy(PICTURES), "pictures") is None
    assert payload_problem(_with_wizard(payload=PICTURES)["blueprints"][-1]["payload"], "pictures") is None


def _pictures(change) -> dict:
    payload = copy.deepcopy(PICTURES)
    change(payload["steps"])
    return payload


@pytest.mark.parametrize(
    "change, words",
    [
        (lambda s: s[1].update(multiple="yes"), "multiple is true or false"),
        (lambda s: s[1].update(multiple=False), "assets (cards of the workspace's files) needs multiple: true"),
        (lambda s: s[1].update(entry_type="artwork"), "entry_type or from assets, not both"),
        (lambda s: s[1].update(assets={"mime_type": "image/png"}), "assets is an object of the Assets library's filters"),
        (lambda s: s[1].update(assets={"unused": "yes"}), "assets.unused is true or false"),
        (lambda s: s[1].update(assets={"tag": 3}), "assets.tag is text"),
        (lambda s: s[1].update(picture="image"), "picture is for entries"),
        (lambda s: s[1].update(assets={"collection": "${nope}"}), "uses ${nope}, which no earlier step sets"),
        (lambda s: s[2].update(create={"fields": ["build"]}), "cannot create"),
        (lambda s: s[1].update(**{"as": "page"}), "the page uses that name itself"),
        (lambda s: s[1].update(**{"as": "per"}), "the page uses that name itself"),
        # A list of picks is no single entry: a field, a scope, an entry to edit or a parent cannot take it.
        (
            lambda s: s.append({"id": "f", "kind": "form", "title": "F", "entry": "shortlist", "fields": ["build"]}),
            "a multi-select step's list of picks",
        ),
        (
            lambda s: s.append({"id": "c", "kind": "choose", "title": "C", "as": "c", "entry_type": "x", "scope": {"a": "${shortlist}"}}),
            "a field holds one value",
        ),
        (
            lambda s: s.append(
                {"id": "l", "kind": "list", "title": "L", "entry_type": "x", "parent": "shortlist", "parent_field": "a", "columns": ["a"]}
            ),
            "not one entry",
        ),
        (lambda s: s[3].update(show={"entry": "pictures", "fields": ["a"]}), "show needs entry"),
        (lambda s: s[3].update(selection="world"), "selection names 'world', which no earlier multi-select step"),
        (lambda s: s[1].update(selection="pictures"), "selection names 'pictures'"),  # its own picks are not earlier
    ],
)
def test_a_wrong_multi_select_says_what_is_wrong(change, words):
    problem = payload_problem(_pictures(change), "pictures")
    assert problem and words in problem, problem


def test_a_single_choose_step_is_checked_as_before():
    """multiple left out (or false) is today's one pick: an entry later steps may edit, scope by or open."""
    payload = copy.deepcopy(WIZARD)
    payload["steps"][0]["multiple"] = False
    assert payload_problem(payload, "narrate") is None


# --- a list without a parent (Art price check) ----------------------------------------------------------------------------------------

PRICE_CHECK = {
    "title": "Art price check",
    "steps": [
        {
            "id": "pieces",
            "kind": "list",
            "title": "Check each piece",
            "entry_type": "artwork",
            "where": [{"field": "publish_status", "op": "eq", "value": "published"}, {"field": "status", "op": "eq", "value": "available"}],
            "or_where": [
                {"field": "publish_status", "op": "eq", "value": "published"},
                {"field": "status", "op": "eq", "value": "sold"},
                {"field": "sellOnline", "op": "eq", "value": True},
            ],
            "columns": ["price", "shippingFee", "sellOnline"],
            "check": {"field": "priceChecked", "label": "Looks right"},
            "flags": [
                {"label": "No price", "where": [{"field": "price", "op": "missing"}]},
                {"label": "Not for sale online", "where": [{"field": "sellOnline", "op": "neq", "value": True}], "attention": False},
            ],
            "facet": "group",
            "fill": ["shippingFee"],
            "picture": "image",
            "subtitle": ["size", "medium"],
        },
        {
            "id": "done",
            "kind": "review",
            "title": "How it stands",
            "checks": [
                {
                    "label": "Every piece for sale has a price",
                    "query": {
                        "entry_type": "artwork",
                        "status": "published",
                        "fields": {"status": "available"},
                        "where": [{"field": "price", "op": "missing"}],
                    },
                    "op": "eq",
                    "value": 0,
                    "step": "pieces",
                }
            ],
        },
    ],
}


def _price_check(change) -> str | None:
    payload = copy.deepcopy(PRICE_CHECK)
    change(payload["steps"][0])
    return payload_problem(payload, "check-prices")


def test_a_list_without_a_parent_lists_the_entries_a_where_finds_and_edits_only_its_columns():
    assert payload_problem(PRICE_CHECK, "check-prices") is None
    assert _price_check(lambda s: [s.pop(k) for k in ("or_where", "flags", "check", "facet", "fill", "picture", "subtitle")]) is None
    assert _price_check(lambda s: s.pop("where") and s.pop("or_where")) is None  # every entry of the type
    assert _price_check(lambda s: s.update(add=False)) is None
    # A where may read an earlier single choice, as a scope does.
    payload = copy.deepcopy(PRICE_CHECK)
    payload["steps"].insert(0, {"id": "s", "kind": "choose", "title": "Series", "as": "series", "entry_type": "series"})
    payload["steps"][1]["where"].append({"field": "series", "op": "eq", "value": "${series}"})
    assert payload_problem(payload, "check-prices") is None


@pytest.mark.parametrize(
    ("change", "words"),
    [
        (lambda s: s.update(add={"fields": ["price"]}), "adds nothing"),
        (lambda s: s.update(create_data={"group": "available"}), "adds nothing"),
        (lambda s: s.update(where=[]), "1 to 6 conditions"),
        (lambda s: s.update(where=[{"field": "price", "op": "about"}]), "op is one of"),
        (lambda s: s.update(where=[{"field": "the price", "op": "eq"}]), "on a field key"),
        (lambda s: s.update(where=[{"field": "price", "op": "eq", "value": "${nope}"}]), "nope"),
        (lambda s: s.pop("where"), "give where too"),
        (lambda s: s.update(flags=[]), "1 to 6 flags"),
        (lambda s: s.update(flags=[{"label": "", "where": [{"field": "price", "op": "missing"}]}]), "needs a label"),
        (lambda s: s.update(flags=[{"label": "No price", "where": [{"field": "price", "op": "eq", "value": "${x}"}]}]), "uses no"),
        (lambda s: s.update(flags=[{"label": "No price", "where": [{"field": "price", "op": "missing"}], "attention": "yes"}]), "attention"),
        (lambda s: s.update(check={"field": "priceChecked"}), "check is {field, label}"),
        (lambda s: s.update(check={"field": "price checked", "label": "Looks right"}), "check is {field, label}"),
        (lambda s: s.update(facet="the group"), "facet"),
        (lambda s: s.update(fill=["note"]), "which columns does not have"),
        (lambda s: s.update(picture="Main Image"), "picture must be a field key"),
        (lambda s: s.update(subtitle=["a", "b", "c", "d"]), "up to three"),
        (lambda s: s.update(columns=[]), "columns"),
        (lambda s: s.update(entry_type=""), "entry_type"),
        (lambda s: s.update(parent="x"), "needs parent_field"),
        (lambda s: s.update(parent="story", parent_field="x"), "for a list without a parent"),
    ],
)
def test_a_wrong_list_without_a_parent_says_what_is_wrong(change, words):
    problem = _price_check(change)
    assert problem is not None and words in problem, problem


def test_a_parents_list_is_checked_as_before_and_takes_none_of_the_scoped_settings():
    assert payload_problem(WIZARD, "narrate") is None
    for key, value in (
        ("where", [{"field": "a", "op": "eq", "value": "b"}]),
        ("check", {"field": "done", "label": "Done"}),
        ("facet", "role"),
        ("picture", "face"),
    ):
        payload = copy.deepcopy(WIZARD)
        payload["steps"][5][key] = value
        problem = payload_problem(payload, "narrate")
        assert problem is not None and "for a list without a parent" in problem, problem


@pytest.mark.parametrize("key", ["q", "filter", "facet"])
def test_a_list_s_own_address_parameters_are_never_a_context_key(key):
    payload = copy.deepcopy(WIZARD)
    payload["steps"][2]["as"] = key
    assert "the page uses that name" in payload_problem(payload, "narrate")


def test_a_package_brings_the_price_check_with_the_yes_no_field_it_marks(db_session, workspace):  # noqa: F811
    """The check field arrives with the package (entry_fields adds what the type lacks and leaves the rest), and the wizard is data."""
    artwork = EntryTypes(
        session=db_session,
        group_id=workspace.id,
        name="Artwork",
        slug="artwork",
        schema_json={
            "fields": [{"key": "price", "label": "Price", "type": "text"}, {"key": "sellOnline", "label": "Sell online", "type": "boolean"}]
        },
    )
    db_session.add(artwork)
    db_session.commit()
    manifest = _manifest("gallery")
    manifest["blueprints"] = [
        {
            "kind": "entry_fields",
            "slug": "price-check-field",
            "name": "Price checked",
            "payload": {
                "entry_type": "artwork",
                "fields": [
                    {"key": "priceChecked", "label": "Price checked", "type": "boolean"},
                    {"key": "price", "label": "Something else", "type": "number"},
                ],
            },
        },
        _wizard_blueprint("check-prices", PRICE_CHECK),
    ]
    service.install(db_session, workspace.id, service.parse_manifest(manifest), actor_id=workspace.user_id)
    db_session.commit()
    db_session.refresh(artwork)
    fields = {f["key"]: f for f in artwork.schema_json["fields"]}
    assert fields["priceChecked"]["type"] == "boolean"
    assert fields["price"] == {"key": "price", "label": "Price", "type": "text"}  # an existing field is never changed
    assert [w.slug for w in service.list_wizards(db_session, workspace.id)] == ["check-prices"]


# ── Entries from the pictures picked: a template to choose, and the workflow that makes them ────────────────────────────────────────────

FROM_PICTURES = {
    "title": "Add artwork from pictures",
    "steps": [
        {
            "id": "pictures",
            "kind": "choose",
            "title": "Pick the pictures",
            "as": "pictures",
            "multiple": True,
            "assets": {"asset_type": "image", "unused": True},
        },
        {"id": "template", "kind": "option", "title": "What are they?", "as": "template", "templates": "artwork"},
        {
            "id": "make",
            "kind": "run",
            "title": "Check and make",
            "workflow": "artwork-from-pictures",
            "inputs": {"pictures": "${pictures}", "template": "${template}"},
            "button": "Make these ${count} works",
            "empty": "Every picture you picked has its work now.",
        },
    ],
    "again": {"label": "Add more pictures", "step": "pictures"},
}
ORNAMENT = {"slug": "ornament", "name": "Ornament", "fields": {"price": "$85", "sellOnline": True}, "asset_field": "image"}
MAKE_THEM = {
    "trigger": {
        "type": "manual",
        "inputs": [{"name": "pictures", "label": "Pictures", "type": "textarea"}, {"name": "template", "label": "Template", "type": "text"}],
    },
    "actions": [
        {
            "id": "preview",
            "kind": "create_entries_from_template",
            "entry_type": "artwork",
            "template": "${input.template}",
            "assets": "${input.pictures}",
        },
        {
            "id": "make",
            "kind": "create_entries_from_template",
            "mode": "create",
            "entry_type": "artwork",
            "template": "${input.template}",
            "assets": "${input.pictures}",
            "confirm_total": "${steps.preview.output.todo}",
        },
    ],
}


def test_an_option_step_may_offer_an_entry_types_templates_as_its_choices():
    assert payload_problem(FROM_PICTURES, "from-pictures") is None


@pytest.mark.parametrize(
    ("change", "says"),
    [
        ({"options": [{"value": "a", "label": "A"}, {"value": "b", "label": "B"}]}, "options or templates, not both"),
        ({"templates": ["artwork"]}, "templates is the slug of the entry type"),
        ({"templates": "Art Work"}, "templates is the slug of the entry type"),
        ({"optional": "yes"}, "optional is true or false"),
        ({"as": "pictures"}, "already set by an earlier step"),
    ],
)
def test_a_templates_option_step_that_is_wrong_says_why(change, says):
    payload = copy.deepcopy(FROM_PICTURES)
    payload["steps"][1].update(change)
    assert says in (payload_problem(payload, "from-pictures") or "")


def test_a_package_adds_a_template_to_a_type_the_workspace_has_and_brings_the_setup_that_uses_it(db_session, workspace):  # noqa: F811
    """The type is the workspace's own (the package declares only the template), so an update adds the template and leaves the type's
    fields as they are; the workflow the run step starts arrives switched off, as every packaged workflow does."""
    from marvin.db.models.groups.automations import WorkspaceAutomationModel

    fields = [
        {"key": "image", "label": "Image", "type": "asset"},
        {"key": "price", "label": "Price", "type": "text"},
        {"key": "sellOnline", "label": "Sell online", "type": "boolean"},
    ]
    artwork = EntryTypes(session=db_session, group_id=workspace.id, name="Artwork", slug="artwork", schema_json={"fields": fields})
    db_session.add(artwork)
    db_session.commit()
    manifest = _manifest("gallery")
    manifest["blueprints"] = [
        {"kind": "entry_type", "slug": "artwork", "name": "Artwork", "payload": {"name": "Artwork", "templates_json": [ORNAMENT]}},
        {
            "kind": "workflow",
            "slug": "artwork-from-pictures",
            "name": "Artwork from pictures",
            "payload": {"name": "Artwork from pictures", "definition": MAKE_THEM},
        },
        _wizard_blueprint("from-pictures", FROM_PICTURES),
    ]

    found = service.update(db_session, workspace.id, service.parse_manifest(manifest), actor_id=workspace.user_id)
    db_session.commit()

    by_slug = {i.slug: i for i in found.items}
    assert (by_slug["artwork"].status, by_slug["artwork"].detail) == ("updated", "added template ornament")
    db_session.refresh(artwork)
    assert artwork.schema_json["fields"] == fields  # the type's own fields are untouched
    [template] = artwork.templates_json
    assert (template["slug"], template["status"], template["asset_role"], template["fields"]["price"]) == ("ornament", "inbox", "featured", "$85")
    assert db_session.query(WorkspaceAutomationModel).filter_by(group_id=workspace.id, slug="artwork-from-pictures").one().enabled is False
    assert [w.slug for w in service.list_wizards(db_session, workspace.id)] == ["from-pictures"]
    again = service.update(db_session, workspace.id, service.parse_manifest(manifest), preview_only=True, actor_id=workspace.user_id)
    assert {i.slug: i.status for i in again.items}["artwork"] == "current"  # a second update has nothing to add


def test_a_template_that_does_not_fit_the_workspaces_type_is_refused_and_nothing_else_is_lost(db_session, workspace):  # noqa: F811
    artwork = EntryTypes(
        session=db_session,
        group_id=workspace.id,
        name="Artwork",
        slug="artwork",
        schema_json={"fields": [{"key": "price", "label": "Price", "type": "text"}]},
    )
    db_session.add(artwork)
    db_session.commit()
    manifest = _manifest("gallery")
    manifest["blueprints"] = [
        {"kind": "entry_type", "slug": "artwork", "name": "Artwork", "payload": {"name": "Artwork", "templates_json": [ORNAMENT]}}
    ]
    found = service.update(db_session, workspace.id, service.parse_manifest(manifest), preview_only=True, actor_id=workspace.user_id)
    [item] = found.items
    assert item.status == "blocked" and "'sellOnline' is not a field" in item.detail


def _beats_wizard(**beat) -> dict:
    return {
        "title": "Lines in a beat",
        "steps": [
            {"id": "story", "kind": "choose", "title": "Story", "as": "story", "entry_type": "story"},
            {"id": "beat", "kind": "choose", "title": "Beat", "as": "beat", "entry_type": "beat", "scope": {"story": "${story}"}, **beat},
            {
                "id": "lines",
                "kind": "list",
                "title": "Lines",
                "entry_type": "speech-line",
                "parent_field": "beat",
                "parent": "beat",
                "columns": ["text"],
            },
        ],
    }


def test_a_pick_a_list_and_a_gallery_may_keep_only_what_another_type_points_at():
    lines = {"entry_type": "speech-line", "field": "beat"}
    assert payload_problem(_beats_wizard(only_with=lines), "beats") is None
    assert payload_problem(_beats_wizard(only_without={**lines, "scope": {"story": "${story}"}}), "beats") is None
    assert payload_problem(_takes_wizard(only_with={"entry_type": "speech-line", "field": "take"}), "takes") is None
    listed = _beats_wizard()
    listed["steps"][2]["only_without"] = {"entry_type": "take", "field": "line"}
    assert payload_problem(listed, "beats") is None


@pytest.mark.parametrize(
    ("only", "words"),
    [
        ("speech-line", "only_with is {entry_type, field"),
        ({"entry_type": "speech-line"}, "only_with is {entry_type, field"),
        ({"entry_type": "Speech Line", "field": "beat"}, "only_with is {entry_type, field"),
        ({"entry_type": "speech-line", "field": "beat", "where": []}, "not where"),
        ({"entry_type": "speech-line", "field": "beat", "scope": ["story"]}, "only_with.scope maps"),
        ({"entry_type": "speech-line", "field": "beat", "scope": {"story": "${nope}"}}, "uses ${nope}"),
    ],
)
def test_a_wrong_only_with_says_what_is_wrong(only, words):
    assert words in (payload_problem(_beats_wizard(only_with=only), "beats") or "")


def test_only_with_is_for_entries_not_assets():
    step = {"multiple": True, "assets": {"asset_type": "image"}, "only_with": {"entry_type": "artwork", "field": "image"}}
    wizard = _beats_wizard(**step)
    del wizard["steps"][1]["entry_type"], wizard["steps"][1]["scope"]
    assert "only_with is for entries" in (payload_problem(wizard, "beats") or "")


def test_a_view_takes_the_camel_case_field_keys_a_wizard_takes():
    from marvin.services.blueprints.views import _field

    assert _field({"picture": "sellOnline"}, "picture", "lane") is None


@pytest.mark.parametrize(
    ("script", "ok"),
    [
        (["words"], True),
        (["words", "direction"], True),
        ([], False),
        (["words", "words"], False),
        (["Bad Key"], False),
        ([{"a": 1}], False),
        ("words", False),
        (["a", "b", "c", "d"], False),
    ],
)
def test_an_upload_step_may_name_the_entry_fields_whose_text_the_recorder_shows(script, ok):
    payload = copy.deepcopy(WIZARD)
    step = next(s for s in payload["steps"] if s["kind"] == "upload")
    step["script"] = script
    problem = payload_problem(payload, "narrate")  # a malformed list is a problem to report, never an exception
    assert (problem is None) == ok, problem
    if not ok:
        assert "script is 1 to 3 different field keys" in problem
