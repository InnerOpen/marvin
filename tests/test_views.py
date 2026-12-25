"""Views: a package's ways of looking at an entry (a story's timeline), kept as data in its manifest.

The contract under test: a view definition is checked on its own (a known kind, a spine, lanes that are either `in` a spine item or `placed`
by it, buttons naming a wizard or workflow of the same package), installs as inert data (no row of any kind is made), is replaced by a
reinstall of the same package and refused when another package already brings the slug, and is readable by slug and by entry type. A
wizard's end button may open the entry in a view, as long as the same package brings that view.
"""

import copy
import json

import pytest

from marvin.db.models.groups.packages import WorkspacePackageModel
from marvin.db.models.platform.entry_types import EntryTypes
from marvin.repos.all_repositories import get_repositories
from marvin.repos.seed.workspace_exporter import WorkspaceExporter
from marvin.repos.seed.workspace_seed_loader import WorkspaceSeedLoader
from marvin.schemas.platform.blueprints import Blueprint
from marvin.schemas.platform.views import ViewRead
from marvin.services.blueprints import packages as service
from marvin.services.blueprints.apply import apply_blueprint
from marvin.services.blueprints.packages import PackageError
from marvin.services.blueprints.views import payload_problem
from tests._packages import _manifest, workspace  # noqa: F401  (the fixture)
from tests._routes import api_routes
from tests._wizards import WIZARD, _wizard_blueprint

TIMELINE = {
    "kind": "timeline",
    "title": "Timeline",
    "entry_type": "story",
    "spine": {
        "cards": {
            "intro": {"title": "intro_title", "seconds": "intro_seconds", "default_seconds": 2.5, "label": "Title card"},
            "outro": {"title": "outro_title", "seconds": "outro_seconds", "default_seconds": 3},
        },
        "scene_break": {"field": "scene", "seconds": "scene_break_seconds"},
        "bands": [{"entry_type": "scene", "field": "scene", "title": "Scene"}],
        "run": {"workflow": "kit-mark-sold", "entry": "story", "item": "beats", "field": "number", "label": "Draft", "inputs": {"quality": "draft"}},
        "review": {"ready": ["made"], "keep": "approved", "redo": "redo"},
        "entry_type": "beat",
        "of": "story",
        "order": "number",
        "group": {"entry_type": "chapter", "field": "chapter", "order": "number"},
        "picture": "still",
        "text": "picture",
        "status": "status",
        "seconds": {
            "hold": "hold_seconds",
            "lead": "lead_seconds",
            "gap": "gap_seconds",
            "tail": "tail_seconds",
            "defaults": {"hold": 4, "lead": 0.3, "gap": 0.25, "tail": 0.35},
        },
    },
    "lanes": [
        {
            "id": "lines",
            "title": "Lines",
            "entry_type": "speech-line",
            "of": "story",
            "in": "beat",
            "order": "number",
            "off": "leave_out",
            "text": "text",
            "who": "speaker",
            "audio": "audio",
            "seconds": "duration_seconds",
            "estimate_from": "text",
            "status": "status",
        },
        {
            "id": "sounds",
            "title": "Sounds",
            "entry_type": "sound",
            "placed": {"field": "sounds", "ref": "sound", "at": "at", "volume": "volume", "filter": {"kind": "effect"}},
            "audio": "audio",
            "seconds": "duration_seconds",
            "volume": "volume",
            "status": "status",
        },
        {
            "id": "ambience",
            "title": "Ambience",
            "entry_type": "sound",
            "bed": {
                "via": "scene",
                "entry_type": "scene",
                "field": "ambience",
                "volume": "ambience_volume",
                "item_volume": "ambience_volume",
                "item_field": "ambience",
                "item_heard": "ambience_heard",
                "entry_field": "ambience",
                "entry_volume": "ambience_volume",
                "entry_item_volume": "story_ambience_volume",
                "entry_via_volume": "story_ambience_volume",
                "entry_via_muffled": "story_ambience_muffled",
            },
            "audio": "audio",
            "seconds": "duration_seconds",
            "loop": "loop",
            "volume": "volume",
        },
        {
            "id": "music",
            "title": "Music",
            "entry_type": "sound",
            "bed": {
                "field": "music",
                "item_volume": "music_volume",
                "default_volume": 0.12,
                "fade_in": "fade_in",
                "fade_out": "fade_out",
                "default_fade_out": 2,
                "ramp": 0.5,
                "item_ramp_in": "music_fade_in",
                "item_ramp_out": "music_fade_out",
                "end_fade": "end_fade_seconds",
            },
            "audio": "audio",
            "loop": "loop",
            "volume": "volume",
        },
        {
            "id": "overlay",
            "title": "Overlay",
            "entry_type": "beat",
            "cover": {
                "field": "overlay",
                "blend": "overlay_blend",
                "opacity": "overlay_opacity",
                "via": "scene",
                "entry_type": "scene",
                "card": {"title": "info_title", "text": "info_text", "delay": "overlay_delay", "default_delay": 0.6, "name": "Info card"},
            },
        },
        {
            "id": "camera",
            "title": "Camera",
            "entry_type": "beat",
            "marks": {
                "field": "camera",
                "via": "scene",
                "entry_type": "scene",
                "labels": {"push-in": "Push in"},
                "icons": {"push-in": "⤢"},
                "other": {"field": "move", "label": "Custom move"},
                "merge": ["push-in"],
            },
        },
    ],
    "actions": [
        {"label": "Guided setup", "wizard": "narrate"},
        {"label": "Cut the beats", "workflow": "kit-mark-sold", "run": {"entry": "story", "inputs": {"quality": "draft"}}},
    ],
}


def _view_blueprint(slug="story-timeline", payload=None) -> dict:
    return {"kind": "view", "slug": slug, "name": "Timeline", "payload": copy.deepcopy(payload or TIMELINE)}


def _with_view(slug="story-kit", view_slug="story-timeline", payload=None, wizard=True) -> dict:
    manifest = _manifest(slug)
    if wizard:
        manifest["blueprints"].append(_wizard_blueprint())
    manifest["blueprints"].append(_view_blueprint(view_slug, payload))
    return manifest


# --- the definition on its own ----------------------------------------------------------------------------------------------------------


def test_a_good_view_has_no_problem():
    assert payload_problem(TIMELINE, "story-timeline") is None


def _bad(mutate) -> str | None:
    payload = copy.deepcopy(TIMELINE)
    mutate(payload)
    return payload_problem(payload, "story-timeline")


@pytest.mark.parametrize(
    ("mutate", "words"),
    [
        (lambda p: p.update(kind="gantt"), "kind"),
        (lambda p: p.pop("title"), "title"),
        (lambda p: p.pop("entry_type"), "entry_type"),
        (lambda p: p.pop("spine"), "needs a spine"),
        (lambda p: p["spine"].pop("of"), "needs of"),
        (lambda p: p["spine"].update(picture="Still Image"), "picture must be a field key"),
        (lambda p: p["spine"].update(group={"entry_type": "chapter"}), "group needs field"),
        (lambda p: p["spine"]["seconds"].update(hold=3), "hold must be a field key"),
        (lambda p: p["spine"]["seconds"].update(defaults={"hold": -1}), "0 or more"),
        (lambda p: p["spine"]["seconds"].update(defaults={"pause": 1}), "defaults holds numbers"),
        (lambda p: p["lanes"][0].update(placed={"field": "x", "ref": "y", "at": "z"}), "one of `in`"),
        (lambda p: p["lanes"][0].pop("in"), "one of `in`"),
        (lambda p: p["lanes"][0].pop("of"), "needs of"),
        (lambda p: p["lanes"][1].update(placed={"field": "sounds"}), "placed needs ref"),
        (lambda p: p["lanes"][2]["bed"].pop("entry_type"), "go together"),
        (lambda p: p["lanes"][2]["bed"].pop("field"), "bed needs field"),
        (lambda p: p["lanes"][3].update(bed="music"), "bed is"),
        (lambda p: p["lanes"][3].update(loop=["loop"]), "loop must be a field key"),
        (lambda p: p["lanes"][1].update(id="lines"), "used twice"),
        (lambda p: p["lanes"][1].pop("title"), "needs a title"),
        (lambda p: p["lanes"][0].update(estimate_from=["text"]), "estimate_from must be a field key"),
        (lambda p: p["lanes"][3]["bed"].update(default_volume=1.5), "default_volume must be a number from 0 to 1"),
        (lambda p: p["lanes"][3]["bed"].update(default_fade_out=-1), "default_fade_out must be a number of seconds"),
        (lambda p: p["lanes"][3]["bed"].update(default_fade_in="slow"), "default_fade_in must be a number of seconds"),
        (lambda p: p["lanes"][3]["bed"].update(ramp=-1), "ramp must be a number of seconds"),
        (lambda p: p["lanes"][3]["bed"].update(ramp="slow"), "ramp must be a number of seconds"),
        (lambda p: p["lanes"][3]["bed"].update(item_ramp_in="Slow!"), "item_ramp_in must be a field key"),
        (lambda p: p["lanes"][3]["bed"].update(end_fade="End Fade"), "end_fade must be a field key"),
        (lambda p: p["lanes"][3]["bed"].update(duck="Music Ducking"), "duck must be a field key"),
        (lambda p: p["lanes"][3]["bed"].update(default_volume="loud"), "default_volume must be a number from 0 to 1"),
        (lambda p: p["spine"].update(scene_break="scene"), "scene_break is"),
        (lambda p: p["spine"].update(scene_break={"field": "scene"}), "needs seconds"),
        (lambda p: p["spine"].update(scene_break={"field": "Scene", "seconds": "scene_break_seconds"}), "field must be a field key"),
        (lambda p: p["spine"].update(cards="intro"), "cards is {intro?"),
        (lambda p: p["spine"].update(cards={"middle": {"title": "t"}}), "cards is {intro?"),
        (lambda p: p["spine"].update(cards={"intro": {"seconds": "intro_seconds"}}), "needs title"),
        (lambda p: p["spine"].update(cards={"intro": {"title": "Intro Title"}}), "title must be a field key"),
        (lambda p: p["spine"].update(cards={"intro": {"title": "t", "default_seconds": 0}}), "default_seconds must be"),
        (lambda p: p["spine"].update(cards={"outro": {"title": "t", "label": " "}}), "label is a short text"),
        (lambda p: p["spine"].update(bands="scene"), "bands is a list"),
        (lambda p: p["spine"].update(bands=[{"entry_type": "scene"}]), "needs field"),
        (lambda p: p["spine"].update(bands=[{"entry_type": "Scene", "field": "scene"}]), "entry_type"),
        (lambda p: p["spine"].update(bands=[{"entry_type": "scene", "field": "scene", "title": " "}]), "band title"),
        (lambda p: p["spine"].update(bands=[{"entry_type": "scene", "field": "scene"}, {"entry_type": "place", "field": "scene"}]), "used twice"),
        (
            lambda p: p["spine"].update(
                bands=[{"entry_type": "a", "field": "a"}, {"entry_type": "b", "field": "b"}, {"entry_type": "c", "field": "c"}]
            ),
            "at most 2",
        ),
        (lambda p: p["lanes"][2]["bed"].update(item_field="Own Sound"), "item_field must be a field key"),
        (lambda p: p["lanes"][2]["bed"].update(start_fade="Start Fade"), "start_fade must be a field key"),
        (lambda p: p["lanes"][2]["bed"].update(entry_fade_in=1), "entry_fade_in must be a field key"),
        (lambda p: p["lanes"][2]["bed"].update(item_fade_out="Item Out"), "item_fade_out must be a field key"),
        (lambda p: p["lanes"][2]["bed"].update(entry_field=3), "entry_field must be a field key"),
        (lambda p: p["spine"].update(run="draft"), "run is {workflow"),
        (lambda p: p["spine"].update(run={"workflow": "Draft It", "entry": "story", "item": "beats", "field": "number"}), "run.workflow is"),
        (lambda p: p["spine"].update(run={"workflow": "kit-mark-sold", "entry": "story", "item": "beats"}), "run is {workflow"),
        (
            lambda p: p["spine"].update(run={"workflow": "kit-mark-sold", "entry": "Story", "item": "beats", "field": "number"}),
            "entry must be a field key",
        ),
        (
            lambda p: p["spine"].update(run={"workflow": "kit-mark-sold", "entry": "story", "item": "beats", "field": "number", "label": " "}),
            "run.label",
        ),
        (
            lambda p: p["spine"].update(
                run={"workflow": "kit-mark-sold", "entry": "story", "item": "beats", "field": "number", "inputs": {"q": ["x"]}}
            ),
            "run.inputs is",
        ),
        (lambda p: p["lanes"][1]["placed"].update(filter="effect"), "placed.filter is"),
        (lambda p: p["lanes"][1]["placed"].update(filter={}), "placed.filter is"),
        (lambda p: p["lanes"][1]["placed"].update(filter={"Kind": "effect"}), "placed.filter is"),
        (lambda p: p["lanes"][1]["placed"].update(filter={"kind": 3}), "placed.filter is"),
        (lambda p: p["lanes"][4]["cover"].pop("field"), "cover needs field"),
        (lambda p: p["lanes"][4]["cover"].pop("entry_type"), "cover.via"),
        (lambda p: p["lanes"][4]["cover"].update(blend="Screen!"), "blend must be a field key"),
        (lambda p: p["lanes"][4].update(cover="overlay"), "cover is"),
        (lambda p: p["lanes"][4]["cover"]["card"].pop("title"), "cover.card needs title"),
        (lambda p: p["lanes"][4]["cover"]["card"].update(delay="Late!"), "delay must be a field key"),
        (lambda p: p["lanes"][4]["cover"]["card"].update(default_delay=-1), "default_delay"),
        (lambda p: p["lanes"][4]["cover"]["card"].update(name=""), "cover.card.name"),
        (lambda p: p["lanes"][4]["cover"].update(card="info"), "cover.card is"),
        (lambda p: p["lanes"][4].update(bed={"field": "music"}), "one of `in`"),
        (lambda p: p["lanes"][0].update(off="Leave Out"), "off must be a field key"),
        (lambda p: p["lanes"][5]["marks"].pop("field"), "marks needs field"),
        (lambda p: p["lanes"][5]["marks"].update(field="Camera Move"), "field must be a field key"),
        (lambda p: p["lanes"][5]["marks"].pop("entry_type"), "marks.via"),
        (lambda p: p["lanes"][5]["marks"].pop("via"), "marks.via"),
        (lambda p: p["lanes"][5]["marks"].update(labels={}), "marks.labels is"),
        (lambda p: p["lanes"][5]["marks"].update(labels={"push-in": ""}), "marks.labels is"),
        (lambda p: p["lanes"][5]["marks"].update(icons={"push-in": "x" * 41}), "marks.icons is"),
        (lambda p: p["lanes"][5]["marks"].update(labels={f"v{i}": "x" for i in range(41)}), "marks.labels is"),
        (lambda p: p["lanes"][5]["marks"].update(other={"field": "move"}), "marks.other is"),
        (lambda p: p["lanes"][5]["marks"].update(merge="rocking"), "marks.merge is"),
        (lambda p: p["lanes"][5]["marks"].update(merge=[]), "marks.merge is"),
        (lambda p: p["lanes"][5]["marks"].update(merge=["ok", ""]), "marks.merge is"),
        (lambda p: p["lanes"][5]["marks"].update(other={"label": "Custom"}), "marks.other needs field"),
        (lambda p: p["lanes"][5].update(marks="camera"), "marks is"),
        (lambda p: p["lanes"][5].update(bed={"field": "music"}), "one of `in`"),
        (lambda p: p.update(lanes=p["lanes"] * 2), "at most 6"),
        (lambda p: p["actions"].append({"label": "Both", "wizard": "a", "workflow": "b"}), "either a wizard or a workflow"),
        (lambda p: p["actions"].append({"wizard": "a"}), "needs a label"),
        (lambda p: p["actions"].append({"label": "Go", "wizard": "a", "run": {"entry": "story"}}), "runs a workflow"),
        (lambda p: p["actions"].append({"label": "Go", "workflow": "kit-mark-sold", "run": "now"}), "run is {entry, inputs?}"),
        (lambda p: p["actions"].append({"label": "Go", "workflow": "kit-mark-sold", "run": {"inputs": {}}}), "run is {entry, inputs?}"),
        (
            lambda p: p["actions"].append({"label": "Go", "workflow": "kit-mark-sold", "run": {"entry": "story", "inputs": {"Quality": "draft"}}}),
            "run.inputs is",
        ),
        (
            lambda p: p["actions"].append({"label": "Go", "workflow": "kit-mark-sold", "run": {"entry": "story", "inputs": {"q": ["draft"]}}}),
            "run.inputs is",
        ),
        (lambda p: p.update(sidebar="yes"), "sidebar is true or {label?, icon?}"),
        (lambda p: p.update(sidebar={"title": "Timeline"}), "sidebar is true or {label?, icon?}"),
        (lambda p: p.update(sidebar={"label": ""}), "sidebar.label is a text"),
        (lambda p: p.update(sidebar={"label": "x" * 41}), "sidebar.label is a text"),
        (lambda p: p.update(sidebar={"icon": 3}), "sidebar.icon is a text"),
        (lambda p: p.update(sidebar={"icon": "🎞" * 9}), "sidebar.icon is a text"),
        (lambda p: p.update(picker=True), "picker is {picture?, subtitle?, badges?, strip?, play?}"),
        (lambda p: p.update(picker={"cover": "cover"}), "picker is {picture?"),
        (lambda p: p.update(picker={"picture": "Cover Image"}), "picker: picture must be a field key"),
        (lambda p: p.update(picker={"play": "result.video"}), "picker: play must be a field key"),
        (lambda p: p.update(picker={"subtitle": []}), "picker.subtitle is a field key"),
        (lambda p: p.update(picker={"subtitle": ["a", "b", "c", "d"]}), "picker.subtitle is a field key"),
        (lambda p: p.update(picker={"subtitle": [{"field": "episode", "after": "!"}]}), "picker.subtitle is a field key"),
        (lambda p: p.update(picker={"subtitle": [{"before": "Ep "}]}), "picker.subtitle is a field key"),
        (lambda p: p.update(picker={"subtitle": [{"field": "episode", "before": "Episode number "}]}), "picker.subtitle is a field key"),
        (lambda p: p.update(picker={"badges": "status"}), "picker.badges is a list"),
        (lambda p: p.update(picker={"badges": ["status", "Status"]}), "picker.badges is a list"),
        (lambda p: p.update(picker={"strip": "beats"}), "picker.strip is true or {limit?}"),
        (lambda p: p.update(picker={"strip": {"entry_type": "beat"}}), "picker.strip is true or {limit?}"),
        (lambda p: p.update(picker={"strip": {"limit": 0}}), "picker.strip.limit is a whole number"),
        (lambda p: p.update(picker={"strip": {"limit": 25}}), "picker.strip.limit is a whole number"),
        (lambda p: p.update(picker={"strip": {"limit": True}}), "picker.strip.limit is a whole number"),
        (lambda p: (p["spine"].pop("picture"), p.update(picker={"strip": True})), "the spine needs picture"),
    ],
)
def test_a_wrong_view_says_what_is_wrong(mutate, words):
    problem = _bad(mutate)
    assert problem is not None and words in problem


def _band(**keys) -> dict:
    return {"entry_type": "scene", "field": "scene", "title": "Scene", **keys}


@pytest.mark.parametrize(
    "band",
    [_band(run=True), _band(assign=True), _band(run=True, assign=True), _band(run=False, assign=False)],
)
def test_a_band_may_run_the_item_action_and_take_the_selected_items(band):
    payload = copy.deepcopy(TIMELINE)
    payload["spine"]["bands"] = [band]
    assert payload_problem(payload, "story-timeline") is None


def test_a_band_may_take_the_selected_items_without_a_run_button():
    payload = copy.deepcopy(TIMELINE)
    payload["spine"].pop("run")
    payload["spine"]["bands"] = [_band(assign=True)]
    assert payload_problem(payload, "story-timeline") is None


@pytest.mark.parametrize(
    ("mutate", "words"),
    [
        (lambda p: p["spine"].update(bands=[_band(run="yes")]), "band 'scene' run is true or false"),
        (lambda p: p["spine"].update(bands=[_band(assign=1)]), "band 'scene' assign is true or false"),
        (lambda p: (p["spine"].pop("run"), p["spine"].update(bands=[_band(run=True)])), "band 'scene' has run, which runs spine.run"),
        (lambda p: p["spine"].update(bands=[_band(field="story", assign=True)]), "band 'story' has assign, which writes 'story'"),
    ],
)
def test_a_wrong_band_key_says_what_is_wrong(mutate, words):
    problem = _bad(mutate)
    assert problem is not None and words in problem


@pytest.mark.parametrize("sidebar", [True, False, {}, {"label": "Story timeline"}, {"label": "Timeline", "icon": "🎞"}])
def test_a_view_may_ask_for_a_sidebar_link(sidebar):
    assert payload_problem({**TIMELINE, "sidebar": sidebar}, "story-timeline") is None


# What Screenplay Studio's story timeline declares: a story's cover, its series and episode, its status, its beats' stills and its render.
STUDIO_PICKER = {
    "picture": "cover",
    "subtitle": ["series", {"field": "episode", "before": "Ep "}],
    "badges": ["status"],
    "strip": {"limit": 16},
    "play": "video",
}


@pytest.mark.parametrize(
    "picker",
    [
        *({}, STUDIO_PICKER, {"picture": "cover"}, {"subtitle": "premise"}, {"subtitle": {"field": "episode"}}),
        *({"strip": True}, {"strip": False}, {"play": "video"}),
    ],
)
def test_a_view_may_draw_its_picker_as_cards(picker):
    assert payload_problem({**TIMELINE, "picker": picker}, "story-timeline") is None


def test_a_picker_without_a_strip_needs_no_spine_picture():
    payload = copy.deepcopy(TIMELINE)
    payload["spine"].pop("picture")
    assert payload_problem({**payload, "picker": {"picture": "cover", "play": "video"}}, "story-timeline") is None


def test_a_view_without_lanes_or_actions_is_fine():
    assert payload_problem({"kind": "timeline", "title": "T", "entry_type": "story", "spine": {"entry_type": "beat", "of": "story"}}, "t") is None


def test_a_view_is_a_blueprint_kind_that_takes_no_parameters():
    Blueprint.model_validate(_view_blueprint())
    with pytest.raises(ValueError, match="never required"):
        Blueprint.model_validate({**_view_blueprint(), "required": True})
    with pytest.raises(ValueError, match="spine"):
        Blueprint.model_validate(_view_blueprint(payload={"kind": "timeline", "title": "T", "entry_type": "story"}))


def test_a_view_only_names_a_wizard_or_workflow_its_own_package_brings():
    service.parse_manifest(_with_view())
    stray = _with_view()
    next(b for b in stray["blueprints"] if b["kind"] == "view")["payload"]["actions"][0]["wizard"] = "someone-elses"
    with pytest.raises(PackageError, match="does not bring"):
        service.parse_manifest(stray)
    stray = _with_view()
    next(b for b in stray["blueprints"] if b["kind"] == "view")["payload"]["actions"][1]["workflow"] = "someone-elses"
    with pytest.raises(PackageError, match="does not bring"):
        service.parse_manifest(stray)


def test_a_wizard_opens_its_entry_in_a_view_the_same_package_brings():
    manifest = _with_view()
    wizard = next(b for b in manifest["blueprints"] if b["kind"] == "wizard")
    wizard["payload"]["open"] = {"entry": "story", "label": "Open the story", "view": "story-timeline"}
    service.parse_manifest(manifest)
    wizard["payload"]["open"]["view"] = "someone-elses-view"
    with pytest.raises(PackageError, match="does not bring"):
        service.parse_manifest(manifest)
    wizard["payload"]["open"]["view"] = "Not A Slug"
    with pytest.raises(PackageError, match="slug of a view"):
        service.parse_manifest(manifest)
    assert "view" not in WIZARD.get("open", {})  # the shared fixture was copied, not changed


# --- installing -------------------------------------------------------------------------------------------------------------------------


def test_installing_keeps_a_view_as_data_and_makes_no_row(db_session, workspace):  # noqa: F811
    manifest = service.parse_manifest(_with_view())
    before = db_session.query(EntryTypes).filter_by(group_id=workspace.id).count()

    result = service.install(db_session, workspace.id, manifest, actor_id=workspace.user_id)
    db_session.commit()

    item = next(i for i in result.items if i.kind == "view")
    assert (item.status, item.summary) == ("created", "timeline of a story")
    assert db_session.query(EntryTypes).filter_by(group_id=workspace.id).count() == before + 1  # the manifest's beat type, not a view
    assert db_session.query(EntryTypes).filter_by(group_id=workspace.id, slug="story-timeline").count() == 0
    assert [v.slug for v in service.list_views(db_session, workspace.id)] == ["story-timeline"]
    assert [p.views for p in service.list_packages(db_session, workspace.id)] == [["story-timeline"]]


def test_a_preview_names_the_view_and_leaves_no_trace(db_session, workspace):  # noqa: F811
    result = service.preview(db_session, workspace.id, service.parse_manifest(_with_view()), actor_id=workspace.user_id)

    assert any(i.kind == "view" and i.status == "create" for i in result.items)
    assert service.list_views(db_session, workspace.id) == []


def test_installing_again_replaces_the_view_and_says_so(db_session, workspace):  # noqa: F811
    service.install(db_session, workspace.id, service.parse_manifest(_with_view()), actor_id=workspace.user_id)
    db_session.commit()
    renamed = copy.deepcopy(TIMELINE)
    renamed["title"] = "Story as time"

    result = service.install(db_session, workspace.id, service.parse_manifest(_with_view(payload=renamed)), actor_id=workspace.user_id)
    db_session.commit()

    item = next(i for i in result.items if i.kind == "view")
    assert "replaces" in item.detail
    assert service.get_view(db_session, workspace.id, "story-timeline").name == "Story as time"


def test_another_package_cannot_take_a_view_slug(db_session, workspace):  # noqa: F811
    service.install(db_session, workspace.id, service.parse_manifest(_with_view()), actor_id=workspace.user_id)
    db_session.commit()
    other = service.parse_manifest(_with_view(slug="other-kit", wizard=False, payload={**copy.deepcopy(TIMELINE), "actions": []}))

    previewed = service.preview(db_session, workspace.id, other, actor_id=workspace.user_id)
    assert any(i.kind == "view" and i.status == "blocked" for i in previewed.items)
    with pytest.raises(PackageError, match="a view with slug 'story-timeline' is already brought by"):
        service.install(db_session, workspace.id, other, actor_id=workspace.user_id)


def test_a_view_is_not_applied_on_its_own(db_session, workspace):  # noqa: F811
    result = apply_blueprint(db_session, workspace.id, Blueprint.model_validate(_view_blueprint()))

    assert result.created is False and "with its package" in result.detail
    assert db_session.query(EntryTypes).filter_by(group_id=workspace.id, slug="story-timeline").count() == 0


def test_a_restored_package_brings_back_its_views_and_wizards(db_session, workspace):  # noqa: F811
    service.install(db_session, workspace.id, service.parse_manifest(_with_view()), actor_id=workspace.user_id)
    db_session.commit()
    repos = get_repositories(db_session, group_id=workspace.id)
    bundle = json.loads(json.dumps(WorkspaceExporter(repos)._export_packages()))
    db_session.query(WorkspacePackageModel).filter_by(group_id=workspace.id).delete()
    db_session.commit()

    WorkspaceSeedLoader(get_repositories(db_session, group_id=None))._load_data({"packages": bundle}, target_group_id=str(workspace.id))

    assert [v.slug for v in service.list_views(db_session, workspace.id)] == ["story-timeline"]
    assert [w.slug for w in service.list_wizards(db_session, workspace.id)] == ["narrate"]


def test_a_view_is_read_by_slug_and_by_entry_type(db_session, workspace):  # noqa: F811
    service.install(db_session, workspace.id, service.parse_manifest(_with_view()), actor_id=workspace.user_id)
    db_session.commit()

    found = service.get_view(db_session, workspace.id, "story-timeline")

    assert isinstance(found, ViewRead) and (found.package, found.kind, found.entry_type) == ("story-kit", "timeline", "story")
    assert [lane["id"] for lane in found.definition["lanes"]] == ["lines", "sounds", "ambience", "music", "overlay", "camera"]
    assert service.get_view(db_session, workspace.id, "missing") is None
    assert [v.slug for v in service.list_views(db_session, workspace.id, entry_type="story")] == ["story-timeline"]
    assert service.list_views(db_session, workspace.id, entry_type="beat") == []
    # The list carries no definition unless asked: by spine type (an entry of that type needs the lanes) or explicitly.
    assert service.list_views(db_session, workspace.id)[0].definition == {}
    by_spine = service.list_views(db_session, workspace.id, spine_type="beat")
    assert [v.slug for v in by_spine] == ["story-timeline"] and by_spine[0].definition["spine"]["entry_type"] == "beat"
    assert service.list_views(db_session, workspace.id, spine_type="story") == []
    assert service.list_views(db_session, workspace.id, with_definition=True)[0].definition["kind"] == "timeline"


def test_the_list_carries_a_views_sidebar_key_and_nothing_else_of_its_definition(db_session, workspace):  # noqa: F811
    manifest = _with_view(payload={**TIMELINE, "sidebar": {"label": "Story timeline"}})
    service.install(db_session, workspace.id, service.parse_manifest(manifest), actor_id=workspace.user_id)
    db_session.commit()

    assert service.list_views(db_session, workspace.id)[0].definition == {"sidebar": {"label": "Story timeline"}}
    assert service.list_views(db_session, workspace.id, entry_type="story")[0].definition == {"sidebar": {"label": "Story timeline"}}
    assert service.list_views(db_session, workspace.id, with_definition=True)[0].definition["lanes"]


@pytest.mark.parametrize(("sidebar", "listed"), [({}, {"sidebar": {}}), (True, {"sidebar": True}), (False, {})])
def test_a_sidebar_key_with_defaults_is_listed_and_false_is_not(db_session, workspace, sidebar, listed):  # noqa: F811
    manifest = _with_view(payload={**TIMELINE, "sidebar": sidebar})
    service.install(db_session, workspace.id, service.parse_manifest(manifest), actor_id=workspace.user_id)
    db_session.commit()

    assert service.list_views(db_session, workspace.id)[0].definition == listed


def test_the_view_routes_exist_and_need_a_login(client):
    from marvin.app import app

    paths = {(tuple(sorted(r.methods - {"HEAD", "OPTIONS"})), r.path) for r in api_routes(app) if "/groups/views" in r.path}
    assert (("GET",), "/api/groups/views") in paths and (("GET",), "/api/groups/views/{slug}") in paths
    assert client.get("/api/groups/views").status_code in (401, 403)


def test_a_lane_may_open_a_guided_setup_instead_of_the_piece_page():
    payload = copy.deepcopy(TIMELINE)
    payload["lanes"][0]["open"] = {"wizard": "narrate"}
    assert payload_problem(payload, "story-timeline") is None


@pytest.mark.parametrize(("opens", "words"), [("narrate", "open is"), ({"wizard": "Not A Slug"}, "open"), ({}, "open")])
def test_a_wrong_lane_open_says_what_is_wrong(opens, words):
    payload = copy.deepcopy(TIMELINE)
    payload["lanes"][0]["open"] = opens
    assert words in (payload_problem(payload, "story-timeline") or "")


def test_a_lane_only_opens_a_setup_its_own_package_brings():
    manifest = _with_view()
    view = next(b for b in manifest["blueprints"] if b["kind"] == "view")
    view["payload"]["lanes"][0]["open"] = {"wizard": "narrate"}  # the wizard of this manifest
    service.parse_manifest(manifest)
    view["payload"]["lanes"][0]["open"] = {"wizard": "someone-elses"}
    with pytest.raises(PackageError, match="does not bring"):
        service.parse_manifest(manifest)


def test_a_view_may_name_the_field_that_holds_the_shape_of_the_picture_and_it_must_be_a_field_key():
    good = copy.deepcopy(TIMELINE)
    good["aspect"] = "format"
    assert payload_problem(good, "story-timeline") is None
    for bad in ("bad key", 3, ""):
        good["aspect"] = bad
        assert "aspect must be a field key" in (payload_problem(good, "story-timeline") or "")


@pytest.mark.parametrize(
    "review, words",
    [
        ("keep", "review is {ready"),
        ({"ready": [], "keep": "approved", "redo": "redo"}, "one to six statuses"),
        ({"ready": ["Made"], "keep": "approved", "redo": "redo"}, "one to six statuses"),
        ({"ready": ["a", "b", "c", "d", "e", "f", "g"], "keep": "approved", "redo": "redo"}, "one to six statuses"),
        ({"ready": ["made"], "redo": "redo"}, "review.keep"),
        ({"ready": ["made"], "keep": "approved", "redo": 3}, "review.redo"),
    ],
)
def test_a_wrong_review_says_what_is_wrong(review, words):
    payload = copy.deepcopy(TIMELINE)
    payload["spine"]["review"] = review
    assert words in (payload_problem(payload, "story-timeline") or "")


def test_a_review_needs_the_field_that_holds_the_status():
    payload = copy.deepcopy(TIMELINE)
    del payload["spine"]["status"]
    assert "spine needs `status`" in payload_problem(payload, "story-timeline")


@pytest.mark.parametrize("key", ["entry_item_volume", "entry_via_volume", "entry_via_muffled", "item_heard"])
def test_a_wrong_story_bed_field_says_which_key(key):
    payload = copy.deepcopy(TIMELINE)
    ambience = next(lane for lane in payload["lanes"] if lane.get("bed", {}).get("entry_field"))
    ambience["bed"][key] = "Bad Key"
    assert key in (payload_problem(payload, "story-timeline") or "")


def test_a_wrong_cue_level_key_says_which_key():
    payload = copy.deepcopy(TIMELINE)
    lane = next(lane for lane in payload["lanes"] if lane.get("placed"))
    lane["placed"]["volume"] = "Bad Key"
    assert "placed: volume must be a field key" in (payload_problem(payload, "story-timeline") or "")


def test_a_lane_may_name_the_field_holding_a_recordings_peaks_for_its_waveform():
    assert _bad(lambda p: p["lanes"][0].update(waveform="waveform")) is None
    assert "waveform" in (_bad(lambda p: p["lanes"][0].update(waveform="not a field")) or "")  # a field name, like audio


def test_a_timeline_without_the_timing_keys_is_checked_as_before():
    # a view written before picture leads, nudges and overlays (the Studio's up to v213) is still good, with or without `seconds`
    assert payload_problem(TIMELINE, "story-timeline") is None
    assert _bad(lambda p: p["spine"].pop("seconds")) is None


def test_a_timeline_may_name_the_entrys_silences_a_picture_lead_overlays_and_line_nudges():
    def timed(p):
        entry = {"lead": "line_lead", "gap": "line_gap", "tail": "line_tail", "picture_lead": "picture_lead"}
        p["spine"]["seconds"].update(picture_lead="picture_lead", entry=entry)
        p["spine"]["starts_during"] = "starts_during"
        p["lanes"][0].update(nudge="nudge", simultaneous="simultaneous", words="words")

    assert _bad(timed) is None


@pytest.mark.parametrize(
    ("mutate", "words"),
    [
        (lambda p: p["spine"]["seconds"].update(picture_lead="Bad Key"), "seconds: picture_lead must be a field key"),
        (lambda p: p["spine"]["seconds"].update(entry="line_lead"), "seconds.entry names fields"),
        (lambda p: p["spine"]["seconds"].update(entry={"pause": "line_pause"}), "seconds.entry names fields"),
        (lambda p: p["spine"]["seconds"].update(entry={"lead": "Bad Key"}), "seconds.entry: lead must be a field key"),
        (lambda p: p["spine"].update(starts_during="Bad Key"), "starts_during must be a field key"),
        (lambda p: p["lanes"][0].update(nudge="Bad Key"), "nudge must be a field key"),
        (lambda p: p["lanes"][0].update(simultaneous=True), "simultaneous must be a field key"),
        (lambda p: p["lanes"][1].update(nudge="nudge"), "are for an `in` lane"),
    ],
)
def test_a_wrong_timing_key_says_what_is_wrong(mutate, words):
    assert words in (_bad(mutate) or "")


def test_a_timeline_may_name_the_flag_that_makes_an_items_picture_a_cut_in():
    # the bare field key, or the object that also names the transition fields: both are good, and a view that names neither is checked as before
    assert _bad(lambda p: p["spine"].update(cut_in="cut_in")) is None
    assert _bad(lambda p: p["spine"].update(cut_in={"field": "cut_in"})) is None
    named = {"field": "cut_in", "transition": "transition", "transition_seconds": "transition_seconds"}
    assert _bad(lambda p: p["spine"].update(cut_in=named)) is None
    assert _bad(lambda p: p["spine"].update(cut_in=None)) is None


@pytest.mark.parametrize(
    ("mutate", "words"),
    [
        (lambda p: p["spine"].update(cut_in="Bad Key"), "cut_in must be a field key"),
        (lambda p: p["spine"].update(cut_in=True), "cut_in is a field key, or {field, transition?, transition_seconds?}"),
        (lambda p: p["spine"].update(cut_in=["cut_in"]), "cut_in is a field key, or"),
        (lambda p: p["spine"].update(cut_in={"transition": "transition"}), "cut_in needs field, a field key"),
        (lambda p: p["spine"].update(cut_in={"field": "Bad Key"}), "cut_in: field must be a field key"),
        (lambda p: p["spine"].update(cut_in={"field": "cut_in", "transition": "Bad Key"}), "cut_in: transition must be a field key"),
        (lambda p: p["spine"].update(cut_in={"field": "cut_in", "transition_seconds": 0.4}), "cut_in: transition_seconds must be a field key"),
        (lambda p: p["spine"].update(cut_in={"field": "cut_in", "seconds": "x"}), "cut_in is a field key, or"),
    ],
)
def test_a_wrong_cut_in_key_says_what_is_wrong(mutate, words):
    assert words in (_bad(mutate) or "")


def test_a_timeline_may_name_a_list_of_cues_on_words():
    assert _bad(lambda p: p["spine"].update(word_cues={"field": "cues", "lane": "lines", "sounds": "sounds"})) is None
    assert _bad(lambda p: p["spine"].update(word_cues={"field": "cues", "lane": "lines"})) is None


@pytest.mark.parametrize(
    ("word_cues", "words"),
    [
        ("cues", "word_cues is {field, lane, sounds?}"),
        ({"field": "cues", "lane": "lines", "extra": 1}, "word_cues is {field, lane, sounds?}"),
        ({"lane": "lines"}, "word_cues needs field"),
        ({"field": "cues", "lane": "sounds"}, "word_cues.lane must be the id of a lane with `in`"),
        ({"field": "cues", "lane": "nope"}, "word_cues.lane must be the id of a lane with `in`"),
        ({"field": "cues", "lane": "lines", "sounds": "lines"}, "word_cues.sounds must be the id of a lane with `placed`"),
    ],
)
def test_a_wrong_word_cues_says_what_is_wrong(word_cues, words):
    assert words in (_bad(lambda p: p["spine"].update(word_cues=word_cues)) or "")


CLIP = {"field": "clip", "lane": "lines", "audio": "clip_audio", "volume": "clip_volume", "start": "clip_start", "seconds": "clip_seconds"}


def test_a_timeline_may_name_an_items_clip_and_older_ones_need_not():
    assert _bad(lambda p: p["spine"].update(clip=CLIP)) is None
    assert _bad(lambda p: p["spine"].update(clip={"field": "clip"})) is None  # its sound is then drawn nowhere, but the item is as long
    assert _bad(lambda p: None) is None


@pytest.mark.parametrize(
    ("clip", "words"),
    [
        ("clip", "clip is {field, lane?,"),
        ({**CLIP, "extra": "x"}, "clip is {field, lane?,"),
        ({"lane": "lines"}, "clip needs field"),
        ({**CLIP, "poster": "Clip Poster"}, "clip: poster must be a field key"),
        ({**CLIP, "lane": "sounds"}, "clip.lane must be the id of a lane with `in`"),
    ],
)
def test_a_wrong_clip_says_what_is_wrong(clip, words):
    assert words in (_bad(lambda p: p["spine"].update(clip=clip)) or "")


def test_a_clip_and_a_lane_may_name_the_recording_their_facts_are_read_from():
    """C3: `clip.recording` and a lane's `recording` name the field holding the entry's Recording slug; a view without them is as before."""
    assert _bad(lambda p: p["spine"].update(clip={**CLIP, "recording": "recording"})) is None
    assert _bad(lambda p: p["lanes"][0].update(recording="recording")) is None
    assert _bad(lambda p: p["lanes"][1].update(recording="recording")) is None  # a placed lane (the sounds) too


@pytest.mark.parametrize(
    ("mutate", "words"),
    [
        (lambda p: p["spine"].update(clip={**CLIP, "recording": "Recording"}), "clip: recording must be a field key"),
        (lambda p: p["spine"].update(clip={**CLIP, "recording": 3}), "clip: recording must be a field key"),
        (lambda p: p["lanes"][0].update(recording="the take"), "recording must be a field key"),
        (lambda p: (p["lanes"][0].pop("audio"), p["lanes"][0].update(recording="recording")), "recording needs audio"),
    ],
)
def test_a_wrong_recording_key_says_what_is_wrong(mutate, words):
    assert words in (_bad(mutate) or "")


PLAN = {
    "kind": "timeline",
    "title": "Agenda",
    "unit": "minutes",
    "entry_type": "event",
    "spine": {
        "entry_type": "session",
        "of": "event",
        "order": "order",
        "picture": "picture",
        "seconds": {"hold": "minutes", "defaults": {"hold": 30}},
    },
    "lanes": [
        {"id": "people", "title": "People", "entry_type": "speaker", "of": "event", "in": "session", "who": "role", "seconds": "minutes"},
        {"id": "cues", "title": "Cues", "entry_type": "cue", "placed": {"field": "cues", "ref": "cue", "at": "at"}, "seconds": "minutes"},
    ],
    "picker": {"subtitle": "venue", "strip": True},
}


@pytest.mark.parametrize("unit", ["seconds", "minutes", "hours", "days"])
def test_a_view_may_name_the_unit_its_lengths_and_offsets_count(unit):
    assert payload_problem({**PLAN, "unit": unit}, "agenda") is None


def test_a_view_in_seconds_may_say_so_and_keeps_every_key_of_sound():
    # `unit` absent and `unit: seconds` are the same view: the Studio's timeline, sound and all
    assert payload_problem({**TIMELINE, "unit": "seconds"}, "story-timeline") is None
    assert payload_problem(TIMELINE, "story-timeline") is None


@pytest.mark.parametrize("unit", ["weeks", "Minutes", 60, None])
def test_an_unknown_unit_is_refused(unit):
    assert "unit is one of seconds, minutes, hours, days" in (payload_problem({**PLAN, "unit": unit}, "agenda") or "")


@pytest.mark.parametrize(
    ("mutate", "key"),
    [
        (lambda p: p["lanes"][0].update(audio="audio"), "lane 'people' audio"),
        (lambda p: p["lanes"][0].update(estimate_from="text"), "lane 'people' estimate_from"),
        (lambda p: p["lanes"][0].update(words="words"), "lane 'people' words"),
        (lambda p: p["lanes"][0].update(nudge="nudge"), "lane 'people' nudge"),
        (lambda p: p["lanes"][0].update(recording="recording", audio="audio"), "lane 'people' audio"),
        (lambda p: p["lanes"][0].update(waveform="waveform"), "lane 'people' waveform"),
        (lambda p: p["lanes"][1].update(volume="volume"), "lane 'cues' volume"),
        (lambda p: p["lanes"][1].update(loop="loop"), "lane 'cues' loop"),
        (lambda p: p["lanes"][1]["placed"].update(volume="volume"), "lane 'cues' placed.volume"),
        (lambda p: p["lanes"].append({"id": "music", "title": "Music", "entry_type": "sound", "bed": {"field": "music"}}), "lane 'music' bed"),
        (
            lambda p: p["lanes"].append({"id": "overlay", "title": "Overlay", "entry_type": "session", "cover": {"field": "overlay"}}),
            "lane 'overlay' cover",
        ),
        (lambda p: p["spine"].update(clip={"field": "clip"}), "spine.clip"),
        (lambda p: p["spine"].update(word_cues={"field": "cues", "lane": "people"}), "spine.word_cues"),
        (lambda p: p["spine"].update(starts_during="starts_during"), "spine.starts_during"),
        (lambda p: p["spine"].update(cut_in="cut_in"), "spine.cut_in"),
        (lambda p: p["spine"].update(cut_in={"field": "cut_in", "transition": "transition"}), "spine.cut_in"),
        (lambda p: p["spine"]["seconds"].update(picture_lead="picture_lead"), "spine.seconds.picture_lead"),
        (lambda p: p["spine"]["seconds"].update(entry={"picture_lead": "picture_lead"}), "spine.seconds.entry.picture_lead"),
        (lambda p: p["picker"].update(play="video"), "picker.play"),
    ],
)
def test_a_view_in_another_unit_refuses_the_keys_of_sound_and_names_the_one(mutate, key):
    payload = copy.deepcopy(PLAN)
    mutate(payload)
    problem = payload_problem(payload, "agenda") or ""
    assert f"counts in minutes, but {key} is for sound or video" in problem
    assert payload_problem({**payload, "unit": "seconds"}, "agenda") is None, "the same keys are fine in seconds"


def test_a_view_in_another_unit_keeps_what_is_not_sound():
    # bands, groups, cards, marks, a pause between scenes, `simultaneous` (two people at once) and the item's own defaults are not sound
    payload = copy.deepcopy(PLAN)
    payload["spine"].update(
        group={"entry_type": "block", "field": "block"},
        bands=[{"entry_type": "room", "field": "room"}],
        cards={"intro": {"title": "intro_title", "default_seconds": 5}},
        scene_break={"field": "room", "seconds": "room_change"},
    )
    payload["spine"]["seconds"].update(lead="lead", gap="gap", tail="tail", entry={"gap": "gap"})
    payload["lanes"][0]["simultaneous"] = "together"
    payload["lanes"].append({"id": "track", "title": "Track", "entry_type": "session", "marks": {"field": "track"}})
    assert payload_problem({**payload, "unit": "days"}, "agenda") is None


CALENDAR = {
    "kind": "timeline",
    "title": "Team calendar",
    "unit": "days",
    "entry_type": "calendar",
    "range": {"from": "from", "to": "to"},
    "spine": {"entry_type": "milestone", "of": "calendar", "start": "date", "status": "status", "seconds": {"hold": "days"}},
    "lanes": [
        {
            "id": "work",
            "title": "Work",
            "entry_type": "task",
            "of": "calendar",
            "start": "start",
            "seconds": "days",
            "per": "assignee",
            "per_order": "order",
        },
        {"id": "notes", "title": "Notes", "entry_type": "note", "of": "calendar", "in": "milestone", "per": "author"},
    ],
}


@pytest.mark.parametrize("unit", ["minutes", "hours", "days"])
def test_a_view_in_a_unit_of_the_calendar_may_place_items_and_pieces_by_date_and_draw_a_row_per_value(unit):
    assert payload_problem({**CALENDAR, "unit": unit}, "calendar") is None
    # range is optional, and so is either end of it
    assert payload_problem({k: v for k, v in CALENDAR.items() if k != "range"}, "calendar") is None
    assert payload_problem({**CALENDAR, "range": {"from": "from"}}, "calendar") is None


def test_a_view_in_seconds_may_not_place_by_date():
    problem = payload_problem({**CALENDAR, "unit": "seconds"}, "calendar") or ""
    assert "spine.start places items by date, which needs a unit of minutes, hours or days" in problem
    assert "spine.start places items by date" in (payload_problem({k: v for k, v in CALENDAR.items() if k != "unit"}, "calendar") or "")


@pytest.mark.parametrize(
    ("mutate", "words"),
    [
        (lambda p: p["spine"].pop("start"), "lane 'work' of view 'calendar': start places its pieces by date, which needs spine.start"),
        (lambda p: (p["spine"].pop("start"), p["lanes"].pop(0)), "range widens a view placed by date, so the spine needs start"),
        (lambda p: p["spine"].update(start="Date"), "spine: start must be a field key"),
        (lambda p: p["lanes"][0].update(start=3), "start must be a field key"),
        (lambda p: p["lanes"][0].pop("of"), "lane 'work' of view 'calendar' needs of, a field key"),
        (lambda p: p["lanes"][0].update({"in": "milestone"}), "one of `in`"),
        (lambda p: p.update(range={"from": "from", "until": "to"}), "range is {from?, to?}"),
        (lambda p: p.update(range={}), "range is {from?, to?}"),
        (lambda p: p.update(range="from"), "range is {from?, to?}"),
        (lambda p: p.update(range={"to": "To"}), "range: to must be a field key"),
        (lambda p: p["spine"].update(group={"entry_type": "phase", "field": "phase"}), "spine.group follows items one after another"),
        (lambda p: p["spine"].update(bands=[{"entry_type": "phase", "field": "phase"}]), "spine.bands follows items one after another"),
        (
            lambda p: p["spine"].update(bands=[{"entry_type": "phase", "field": "phase", "assign": True}]),
            "spine.bands follows items one after another",
        ),
        (lambda p: p["spine"].update(cards={"intro": {"title": "title"}}), "spine.cards follows items one after another"),
        (lambda p: p["spine"].update(scene_break={"field": "phase", "seconds": "pause"}), "spine.scene_break follows items one after another"),
    ],
)
def test_a_wrong_date_key_says_what_is_wrong(mutate, words):
    payload = copy.deepcopy(CALENDAR)
    mutate(payload)
    assert words in (payload_problem(payload, "calendar") or "")


@pytest.mark.parametrize(
    ("mutate", "words"),
    [
        (lambda p: p["lanes"][0].update(per="Assignee"), "per must be a field key"),
        (lambda p: p["lanes"][0].update(per_order="the order"), "per_order must be a field key"),
        (lambda p: p["lanes"][0].pop("per"), "per_order sorts the rows of per, so it needs per"),
        (
            lambda p: p["lanes"].append({"id": "phase", "title": "Phase", "entry_type": "milestone", "marks": {"field": "phase"}, "per": "owner"}),
            "per splits a lane's pieces into rows, so it is for a lane with in, placed or start",
        ),
        (
            lambda p: p["lanes"][1].update(simultaneous="together"),
            "per draws a row per value, which sound and dragging do not follow: leave out simultaneous",
        ),
    ],
)
def test_a_wrong_per_says_what_is_wrong(mutate, words):
    payload = copy.deepcopy(CALENDAR)
    mutate(payload)
    assert words in (payload_problem(payload, "calendar") or "")


def test_per_in_seconds_keeps_out_of_the_way_of_sound_and_dragging():
    # a plain lane of pieces in a seconds view may be drawn per value; one that plays, or is dragged, may not
    story = copy.deepcopy(TIMELINE)
    story["lanes"][-1] = {
        "id": "notes",
        "title": "Notes",
        "entry_type": "note",
        "of": "story",
        "in": "beat",
        "per": "author",
    }  # in the camera's place
    assert payload_problem(story, "story-timeline") is None
    lines = next(lane for lane in story["lanes"] if lane["id"] == "lines")
    lines["per"] = "speaker"
    assert "per draws a row per value, which sound and dragging do not follow: leave out audio or per" in (
        payload_problem(story, "story-timeline") or ""
    )
    lines.pop("per")
    sounds = next(lane for lane in story["lanes"] if lane.get("placed"))
    sounds["per"] = "kind"
    assert "per" in (payload_problem(story, "story-timeline") or "")
    plan = copy.deepcopy(PLAN)
    plan["lanes"][1]["per"] = "kind"
    assert payload_problem(plan, "agenda") is None, "in another unit a placed lane is not dragged"
    assert "in seconds a placed lane's pieces are dragged on its own rows" in (payload_problem({**plan, "unit": "seconds"}, "agenda") or "")


def _kept(result):
    return {i.kind: i for i in result.items if i.kind in ("wizard", "view")}


def test_an_update_with_the_same_file_says_its_setup_and_view_are_current_not_created(db_session, workspace):  # noqa: F811
    service.install(db_session, workspace.id, service.parse_manifest(_with_view()), actor_id=workspace.user_id)
    db_session.commit()

    for preview in (True, False):
        result = service.update(db_session, workspace.id, service.parse_manifest(_with_view()), preview_only=preview, actor_id=workspace.user_id)
        kept = _kept(result)
        assert {k: i.status for k, i in kept.items()} == {"wizard": "current", "view": "current"}
        assert all("replaces" not in i.detail for i in kept.values())
        assert result.created == 0 and result.updated == 0 and result.current >= 2
    db_session.commit()
    assert service.get_wizard(db_session, workspace.id, "narrate") is not None  # still there


def test_an_update_with_a_changed_setup_or_view_says_it_replaces_the_earlier_one(db_session, workspace):  # noqa: F811
    service.install(db_session, workspace.id, service.parse_manifest(_with_view()), actor_id=workspace.user_id)
    db_session.commit()
    changed = _with_view()
    changed["blueprints"][-1]["payload"]["title"] = "A new title"  # the view; the setup is as it was

    previewed = service.update(db_session, workspace.id, service.parse_manifest(changed), preview_only=True, actor_id=workspace.user_id)
    assert {k: i.status for k, i in _kept(previewed).items()} == {"wizard": "current", "view": "update"}
    assert "replaces this package's earlier version" in _kept(previewed)["view"].detail

    done = service.update(db_session, workspace.id, service.parse_manifest(changed), actor_id=workspace.user_id)
    db_session.commit()
    assert {k: i.status for k, i in _kept(done).items()} == {"wizard": "current", "view": "updated"}
    assert done.created == 0 and done.updated >= 1
    assert service.get_view(db_session, workspace.id, "story-timeline").definition["title"] == "A new title"


def test_a_view_taken_by_another_package_is_still_refused_on_update(db_session, workspace):  # noqa: F811
    service.install(db_session, workspace.id, service.parse_manifest(_with_view()), actor_id=workspace.user_id)
    db_session.commit()

    with pytest.raises(PackageError, match="already brought by"):
        service.update(db_session, workspace.id, service.parse_manifest(_with_view(slug="other-kit")), actor_id=workspace.user_id)
