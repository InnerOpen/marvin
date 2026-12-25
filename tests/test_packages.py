"""Packages: a labelled bundle of blueprints that installs, previews, exports, adopts, switches on and removes.

The contract under test: an install creates what is missing and nothing else, stamps what it creates with the package, starts everything
disabled, and a preview leaves no trace; removing a package ungroups and never deletes content; a file from outside is checked harder than
a blueprint the code ships.
"""

import json
import uuid

import pytest
from pytest import fixture

from marvin.db.models.groups.automations import WorkspaceAutomationModel
from marvin.db.models.groups.groups import Groups
from marvin.db.models.groups.packages import WorkspacePackageModel
from marvin.db.models.platform.collections import Collections
from marvin.db.models.platform.entry_types import EntryTypes
from marvin.db.models.platform.scheduled_tasks import ScheduledTaskModel
from marvin.schemas.platform.packages import PackageExportRequest, PackageManifest
from marvin.services.blueprints import packages as service
from marvin.services.blueprints.packages import PackageError
from tests import _packages
from tests._packages import WORKFLOW_DEFINITION, _manifest
from tests._routes import api_routes

workspace = _packages.workspace


def _workflows(db_session, gid):
    db_session.expire_all()
    return db_session.query(WorkspaceAutomationModel).filter_by(group_id=gid).order_by(WorkspaceAutomationModel.slug).all()


# --- the file ---------------------------------------------------------------------------------------------------------------------------


def test_a_package_file_parses_and_a_bad_one_says_what_is_wrong():
    assert service.parse_manifest(json.dumps(_manifest())).name == "Story kit"
    with pytest.raises(PackageError, match="not valid JSON"):
        service.parse_manifest("{nope")
    with pytest.raises(PackageError, match="JSON object"):
        service.parse_manifest("[1, 2]")
    with pytest.raises(PackageError, match="slug"):
        service.parse_manifest(_manifest(slug="Not A Slug!"))
    with pytest.raises(PackageError, match="blueprints"):
        service.parse_manifest(_manifest(blueprints=[]))


def test_a_package_is_capped_in_size():
    with pytest.raises(PackageError, match="larger than"):
        service.parse_manifest("x" * 2_000_001)


def test_a_connection_wiring_cannot_travel():
    blueprint = {"kind": "event_subscription", "slug": "x", "name": "X", "payload": {"event_type": "e", "action": "a"}}
    with pytest.raises(PackageError, match="not event_subscription"):
        service.parse_manifest(_manifest(blueprints=[blueprint]))


def test_an_id_from_another_workspace_is_refused():
    definition = {**WORKFLOW_DEFINITION, "actions": [{"kind": "entry", "op": "set_data", "data": {"asset": "7c9e6679-7425-40de-944b-e07fc1f90ae7"}}]}
    blueprint = {"kind": "workflow", "slug": "w", "name": "W", "payload": {"name": "W", "definition": definition}}

    with pytest.raises(PackageError, match="belongs to one workspace"):
        service.parse_manifest(_manifest(blueprints=[blueprint]))


def test_a_secret_value_is_refused_but_a_reference_to_one_is_not():
    def with_secret(value):
        definition = {**WORKFLOW_DEFINITION, "actions": [{"kind": "integration", "integration": "x", "action": "y", "args": {"api_key": value}}]}
        return _manifest(blueprints=[{"kind": "workflow", "slug": "w", "name": "W", "payload": {"name": "W", "definition": definition}}])

    with pytest.raises(PackageError, match="secret value"):
        service.parse_manifest(with_secret("sk-live-123"))
    assert service.parse_manifest(with_secret("{{OPENAI_TOKEN}}"))


def test_the_same_blueprint_listed_twice_is_refused():
    one = _manifest()["blueprints"][1]
    with pytest.raises(PackageError, match="listed twice"):
        service.parse_manifest(_manifest(blueprints=[one, one]))


def test_a_file_cannot_claim_an_integration_as_its_source():
    blueprint = {**_manifest()["blueprints"][1], "source": "elevenlabs"}

    assert service.parse_manifest(_manifest(blueprints=[blueprint])).blueprints[0].source == "core"


# --- install, preview ----------------------------------------------------------------------------------------------------------------------


def test_install_creates_what_is_missing_disabled_and_stamped_with_the_package(db_session, workspace):
    manifest = service.parse_manifest(_manifest())

    result = service.install(db_session, workspace.id, manifest, actor_id=workspace.user_id)
    db_session.commit()

    assert (result.created, result.existing, result.blocked) == (3, 0, 0)
    rows = _workflows(db_session, workspace.id)
    assert [r.slug for r in rows] == ["kit-mark-sold", "kit-other"]
    assert all(r.enabled is False and r.source_package == "story-kit" and r.created_by == workspace.user_id for r in rows)
    assert db_session.query(EntryTypes).filter_by(group_id=workspace.id, slug="beat").count() == 1
    kept = db_session.query(WorkspacePackageModel).filter_by(group_id=workspace.id, slug="story-kit").one()
    assert kept.name == "Story kit" and kept.version == "2" and len(kept.manifest["blueprints"]) == 3


def test_installing_again_leaves_what_exists_alone_and_adds_what_is_missing(db_session, workspace):
    service.install(db_session, workspace.id, service.parse_manifest(_manifest()), actor_id=workspace.user_id)
    db_session.commit()
    row = _workflows(db_session, workspace.id)[0]
    row.name = "Renamed here"
    db_session.commit()
    bigger = _manifest(version="3")
    bigger["blueprints"].append(
        {"kind": "workflow", "slug": "kit-new", "name": "Kit: new", "payload": {"name": "Kit: new", "definition": WORKFLOW_DEFINITION}}
    )

    result = service.install(db_session, workspace.id, service.parse_manifest(bigger), actor_id=workspace.user_id)
    db_session.commit()

    assert (result.created, result.existing) == (1, 3)
    assert {r.slug: r.name for r in _workflows(db_session, workspace.id)}[row.slug] == "Renamed here"
    assert db_session.query(WorkspacePackageModel).filter_by(group_id=workspace.id).one().version == "3"


def test_a_preview_says_what_would_happen_and_leaves_nothing_behind(db_session, workspace):
    service.install(
        db_session, workspace.id, service.parse_manifest(_manifest(blueprints=[_manifest()["blueprints"][2]])), actor_id=workspace.user_id
    )
    db_session.commit()

    result = service.preview(db_session, workspace.id, service.parse_manifest(_manifest(slug="other")), actor_id=workspace.user_id)

    by_slug = {i.slug: i for i in result.items}
    assert by_slug["beat"].status == "create" and by_slug["kit-mark-sold"].status == "create"
    assert by_slug["kit-other"].status == "exists"
    assert "entry_published" in by_slug["kit-mark-sold"].summary and "entry" in by_slug["kit-mark-sold"].summary
    db_session.expire_all()
    assert [r.slug for r in _workflows(db_session, workspace.id)] == ["kit-other"]
    assert db_session.query(EntryTypes).filter_by(group_id=workspace.id, slug="beat").count() == 0
    assert db_session.query(WorkspacePackageModel).filter_by(group_id=workspace.id, slug="other").count() == 0


TASK = {
    "kind": "scheduled_task",
    "slug": "kit-sweep",
    "name": "Kit: sweep",
    "payload": {
        "name": "Kit: sweep",
        "task_type": "remove_orphaned_assets",
        "schedule_type": "interval",
        "schedule_config": {"interval_seconds": 3600},
    },
}


def test_a_preview_of_a_package_with_a_scheduled_task_writes_nothing(db_session, workspace):
    manifest = service.parse_manifest(_manifest(blueprints=[*_manifest()["blueprints"], TASK]))

    result = service.preview(db_session, workspace.id, manifest, actor_id=workspace.user_id)
    db_session.rollback()  # as the request's session closing does

    assert {i.slug: i.status for i in result.items}["kit-sweep"] == "create"
    assert db_session.query(ScheduledTaskModel).filter_by(group_id=workspace.id).count() == 0
    assert db_session.query(EntryTypes).filter_by(group_id=workspace.id, slug="beat").count() == 0
    assert _workflows(db_session, workspace.id) == []


def test_installing_a_scheduled_task_gives_it_its_next_run(db_session, workspace):
    manifest = service.parse_manifest(_manifest(blueprints=[TASK]))

    service.install(db_session, workspace.id, manifest, actor_id=workspace.user_id)
    db_session.commit()

    task = db_session.query(ScheduledTaskModel).filter_by(group_id=workspace.id).one()
    assert (task.slug, task.source_package) == ("kit-sweep", "story-kit")
    assert task.next_run_at is not None


def test_a_workflow_that_fails_validation_is_blocked_not_half_installed(db_session, workspace):
    broken = {
        "kind": "workflow",
        "slug": "bad",
        "name": "Bad",
        "payload": {"name": "Bad", "definition": {"trigger": {"type": "telepathy"}, "actions": []}},
    }

    result = service.install(
        db_session, workspace.id, service.parse_manifest(_manifest(blueprints=[broken, _manifest()["blueprints"][1]])), actor_id=workspace.user_id
    )
    db_session.commit()

    assert (result.created, result.blocked) == (1, 1)
    assert [r.slug for r in _workflows(db_session, workspace.id)] == ["kit-mark-sold"]


# --- list, enable, remove ---------------------------------------------------------------------------------------------------------------


def test_the_list_counts_what_a_package_holds_and_enable_switches_on_only_its_workflows(db_session, workspace):
    service.install(db_session, workspace.id, service.parse_manifest(_manifest()), actor_id=workspace.user_id)
    mine = WorkspaceAutomationModel(
        session=db_session,
        group_id=workspace.id,
        name="Mine",
        slug="mine",
        enabled=False,
        definition=WORKFLOW_DEFINITION,
        created_by=workspace.user_id,
    )
    db_session.add(mine)
    db_session.commit()

    [listed] = service.list_packages(db_session, workspace.id)
    assert (listed.slug, listed.workflows, listed.workflows_on, listed.entry_types) == ("story-kit", 2, 0, ["beat"])

    outcome = service.enable(db_session, workspace.id, "story-kit", actor_id=workspace.user_id)

    assert (outcome.switched_on, outcome.already_on) == (2, 0)
    rows = {r.slug: r.enabled for r in _workflows(db_session, workspace.id)}
    assert rows == {"kit-mark-sold": True, "kit-other": True, "mine": False}
    assert service.enable(db_session, workspace.id, "story-kit", actor_id=workspace.user_id).already_on == 2


def test_removing_a_package_ungroups_and_keeps_every_row(db_session, workspace):
    service.install(db_session, workspace.id, service.parse_manifest(_manifest()), actor_id=workspace.user_id)
    db_session.commit()

    assert service.remove(db_session, workspace.id, "story-kit") == 2
    db_session.commit()

    assert [(r.slug, r.source_package) for r in _workflows(db_session, workspace.id)] == [("kit-mark-sold", None), ("kit-other", None)]
    assert db_session.query(EntryTypes).filter_by(group_id=workspace.id, slug="beat").count() == 1
    assert service.list_packages(db_session, workspace.id) == []
    with pytest.raises(LookupError):
        service.remove(db_session, workspace.id, "story-kit")


# --- export, adopt, round trip --------------------------------------------------------------------------------------------------------------


def _own_content(db_session, gid, uid):
    db_session.add(
        EntryTypes(
            session=db_session, group_id=gid, name="Scene", slug="scene", schema_json={"fields": [{"key": "place", "label": "Place", "type": "text"}]}
        )
    )
    db_session.add(
        WorkspaceAutomationModel(
            session=db_session, group_id=gid, name="Make still", slug="make-still", enabled=True, definition=WORKFLOW_DEFINITION, created_by=uid
        )
    )
    db_session.add(
        Collections(
            session=db_session, group_id=gid, name="Stills", slug="stills", is_smart=True, smart_rules={"entry_types": ["scene"], "match": "all"}
        )
    )
    db_session.commit()


def test_export_builds_a_package_from_the_workspaces_own_content(db_session, workspace):
    _own_content(db_session, workspace.id, workspace.user_id)

    manifest = service.export(
        db_session,
        workspace.id,
        PackageExportRequest(slug="world", name="World", workflows=["make-still"], entry_types=["scene"], collections=["stills"]),
    )

    assert {(b.kind, b.slug) for b in manifest.blueprints} == {("workflow", "make-still"), ("entry_type", "scene"), ("collection", "stills")}
    workflow = next(b for b in manifest.blueprints if b.kind == "workflow")
    assert workflow.payload["definition"] == WORKFLOW_DEFINITION
    assert _workflows(db_session, workspace.id)[0].source_package is None  # not adopted unless asked


def test_adopt_groups_existing_rows_without_recreating_them_and_keeps_the_manifest(db_session, workspace):
    _own_content(db_session, workspace.id, workspace.user_id)
    before = _workflows(db_session, workspace.id)[0].id

    service.export(
        db_session, workspace.id, PackageExportRequest(slug="world", name="World", workflows=["make-still"], collections=["stills"], adopt=True)
    )
    db_session.commit()

    [row] = _workflows(db_session, workspace.id)
    assert row.id == before and row.source_package == "world" and row.enabled is True  # same row, still on
    assert db_session.query(Collections).filter_by(group_id=workspace.id, slug="stills").one().source_package == "world"
    assert service.manifest_of(db_session, workspace.id, "world").name == "World"
    [listed] = service.list_packages(db_session, workspace.id)
    assert (listed.workflows, listed.workflows_on, listed.collections) == (1, 1, 1)


def test_adopting_a_row_that_is_in_another_package_is_refused(db_session, workspace):
    _own_content(db_session, workspace.id, workspace.user_id)
    service.export(db_session, workspace.id, PackageExportRequest(slug="one", name="One", workflows=["make-still"], adopt=True))
    db_session.commit()

    with pytest.raises(PackageError, match="already in another package"):
        service.export(db_session, workspace.id, PackageExportRequest(slug="two", name="Two", workflows=["make-still"], adopt=True))


def test_export_refuses_what_is_not_there_and_an_empty_choice(db_session, workspace):
    with pytest.raises(PackageError, match="no workflow 'ghost'"):
        service.export(db_session, workspace.id, PackageExportRequest(slug="x", name="X", workflows=["ghost"]))
    with pytest.raises(PackageError, match="at least one"):
        service.export(db_session, workspace.id, PackageExportRequest(slug="x", name="X"))


def test_export_refuses_a_workflow_that_carries_an_id(db_session, workspace):
    definition = {**WORKFLOW_DEFINITION, "actions": [{"kind": "entry", "op": "attach_asset", "asset": "7c9e6679-7425-40de-944b-e07fc1f90ae7"}]}
    db_session.add(
        WorkspaceAutomationModel(
            session=db_session,
            group_id=workspace.id,
            name="Has id",
            slug="has-id",
            enabled=False,
            definition=definition,
            created_by=workspace.user_id,
        )
    )
    db_session.commit()

    with pytest.raises(PackageError, match="belongs to one workspace"):
        service.export(db_session, workspace.id, PackageExportRequest(slug="x", name="X", workflows=["has-id"]))


def test_a_package_exported_from_one_workspace_installs_the_same_content_into_another(db_session, workspace):
    from marvin.db.models.users.users import Users

    _own_content(db_session, workspace.id, workspace.user_id)
    manifest = service.export(
        db_session,
        workspace.id,
        PackageExportRequest(slug="world", name="World", workflows=["make-still"], entry_types=["scene"], collections=["stills"]),
    )
    other_id, other_user = uuid.uuid4(), uuid.uuid4()
    marker = other_id.hex[:8]
    other = Groups(session=db_session, name=f"pk-{marker}", slug=f"pk-{marker}")
    other.id = other_id
    db_session.add(other)
    db_session.flush()
    db_session.execute(
        Users.__table__.insert().values(
            id=other_user,
            group_id=other_id,
            username=f"u-{marker}",
            email=f"u-{marker}@t.test",
            full_name="U",
            password="x",
            is_superuser=False,
            platform_role="NONE",
            auth_method="MARVIN",
        )  # fmt: skip
    )
    db_session.commit()
    try:
        shipped = service.parse_manifest(
            json.dumps(manifest.model_dump(mode="json", by_alias=True))
        )  # through a file, as a download and upload would

        result = service.install(db_session, other_id, shipped, actor_id=other_user)
        db_session.commit()

        assert (result.created, result.blocked) == (3, 0)
        [wf] = _workflows(db_session, other_id)
        assert (wf.slug, wf.enabled, wf.source_package, wf.definition) == (
            "make-still",
            False,
            "world",
            WORKFLOW_DEFINITION,
        )  # off, even though it was on at home
        assert db_session.query(EntryTypes).filter_by(group_id=other_id, slug="scene").one().schema_json["fields"][0]["key"] == "place"
        assert db_session.query(Collections).filter_by(group_id=other_id, slug="stills").one().source_package == "world"
    finally:
        from marvin.services.group.group_purge import purge_group_dependents

        db_session.rollback()
        purge_group_dependents(db_session, other_id)
        db_session.query(Users).filter(Users.group_id == other_id).delete()
        db_session.query(Groups).filter(Groups.id == other_id).delete()
        db_session.commit()


# --- the API ----------------------------------------------------------------------------------------------------------------------------


def test_the_routes_exist_and_need_a_login(client):
    from marvin.app import app

    paths = {(tuple(sorted(r.methods - {"HEAD", "OPTIONS"})), r.path) for r in api_routes(app) if "/groups/packages" in r.path}
    assert (("GET",), "/api/groups/packages") in paths
    assert (("POST",), "/api/groups/packages/preview") in paths
    assert (("POST",), "/api/groups/packages/install") in paths
    assert (("POST",), "/api/groups/packages/export") in paths
    assert (("GET",), "/api/groups/packages/{slug}/download") in paths
    assert (("POST",), "/api/groups/packages/{slug}/enable") in paths
    assert (("DELETE",), "/api/groups/packages/{slug}") in paths

    assert client.get("/api/groups/packages").status_code in (401, 403)
    assert client.post("/api/groups/packages/install", json=_manifest()).status_code in (401, 403)
    assert client.delete("/api/groups/packages/story-kit").status_code in (401, 403)


def test_the_manifest_round_trips_through_its_own_json():
    manifest = PackageManifest.model_validate(_manifest())

    again = PackageManifest.model_validate(json.loads(json.dumps(manifest.model_dump(mode="json", by_alias=True))))

    assert again == manifest


# --- a Playbook in a package ------------------------------------------------------------------------------------------------------------

PLAYBOOK = "kit-house-style"


def _skill(name=PLAYBOOK):
    return f"---\nname: {name}\ndescription: How the kit writes. Use it when drafting.\n---\n\n# House style\n\nSee references/voice.md.\n"


def _playbook_blueprint(slug=PLAYBOOK, files=None, skill_md=None) -> dict:
    payload = {"skill_md": skill_md or _skill(slug), "files": {"references/voice.md": "Short sentences.\n"} if files is None else files}
    return {"kind": "playbook", "slug": slug, "name": "House style", "payload": payload}


def _with_playbook(**kw) -> dict:
    data = _manifest()
    data["blueprints"].append(_playbook_blueprint(**kw))
    return data


@fixture
def workspace_with_playbooks(db_session, workspace):
    """The workspace, whose Playbook files (assets uploaded by its user) are removed before the fixture deletes that user."""
    from marvin.db.models.platform.assets import Assets

    yield workspace
    db_session.rollback()
    db_session.query(Assets).filter(Assets.group_id == workspace.id).delete()
    db_session.commit()


def _playbook_entry(db_session, gid, slug=PLAYBOOK):
    from marvin.db.models.platform.entries import Entries

    db_session.expire_all()
    return db_session.query(Entries).filter_by(group_id=gid, slug=slug).first()


@pytest.mark.parametrize(
    "bad, message",
    [
        ({"files": {"scripts/run.sh": "x"}}, "script"),
        ({"files": {"references/a.png": "x"}}, "must be one of"),
        ({"files": {f"references/f{i}.md": "x" for i in range(21)}}, "at most 20"),
        ({"skill_md": _skill("other")}, "must equal the blueprint slug"),
    ],
)
def test_a_playbook_that_is_not_plain_text_is_refused_by_the_package(bad, message):
    with pytest.raises(PackageError, match=message):
        service.parse_manifest(_with_playbook(**bad))


def test_a_playbook_is_checked_for_ids_like_the_rest_of_a_package():
    with pytest.raises(PackageError, match="belongs to one workspace"):
        service.parse_manifest(_with_playbook(files={"references/voice.md": "see 7c9e6679-7425-40de-944b-e07fc1f90ae7"}))


def test_installing_a_playbook_makes_a_draft_that_names_its_package(db_session, workspace_with_playbooks):
    workspace = workspace_with_playbooks
    manifest = service.parse_manifest(_with_playbook())

    result = service.install(db_session, workspace.id, manifest, actor_id=workspace.user_id)
    db_session.commit()

    item = next(i for i in result.items if i.kind == "playbook")
    assert item.status == "created" and "draft" in item.summary
    row = _playbook_entry(db_session, workspace.id)
    assert row.status == "draft"
    assert row.metadata_json["installedBy"]["package"] == "story-kit"
    assert row.metadata_json["importReview"]["source"] == {"kind": "package", "name": "story-kit"}


def test_a_preview_checks_a_playbook_without_making_it(db_session, workspace):
    manifest = service.parse_manifest(_with_playbook())

    result = service.preview(db_session, workspace.id, manifest, actor_id=workspace.user_id)

    assert next(i for i in result.items if i.kind == "playbook").status == "create"
    assert _playbook_entry(db_session, workspace.id) is None
    assert _workflows(db_session, workspace.id) == []


def test_installing_again_leaves_the_playbook_as_it_is(db_session, workspace_with_playbooks):
    workspace = workspace_with_playbooks
    manifest = service.parse_manifest(_with_playbook())
    service.install(db_session, workspace.id, manifest, actor_id=workspace.user_id)
    db_session.commit()

    again = service.install(db_session, workspace.id, manifest, actor_id=workspace.user_id)
    previewed = service.preview(db_session, workspace.id, manifest, actor_id=workspace.user_id)

    assert next(i for i in again.items if i.kind == "playbook").status == "exists"
    assert next(i for i in previewed.items if i.kind == "playbook").status == "exists"


def test_a_playbook_name_taken_by_something_else_is_blocked_not_replaced(db_session, workspace_with_playbooks):
    workspace = workspace_with_playbooks
    from marvin.services.playbooks import playbook_type_id

    service.install(db_session, workspace.id, service.parse_manifest(_with_playbook()), actor_id=workspace.user_id)
    db_session.commit()
    mine = _playbook_entry(db_session, workspace.id)
    mine.metadata_json = {k: v for k, v in mine.metadata_json.items() if k != "installedBy"}  # now a person's own Playbook
    db_session.commit()
    assert playbook_type_id(db_session, workspace.id) is not None

    result = service.preview(db_session, workspace.id, service.parse_manifest(_with_playbook()), actor_id=workspace.user_id)

    assert next(i for i in result.items if i.kind == "playbook").status == "blocked"


def test_the_list_names_a_packages_playbooks_and_counts_the_published_ones(db_session, workspace_with_playbooks):
    workspace = workspace_with_playbooks
    service.install(db_session, workspace.id, service.parse_manifest(_with_playbook()), actor_id=workspace.user_id)
    db_session.commit()

    before = service.list_packages(db_session, workspace.id)[0]
    row = _playbook_entry(db_session, workspace.id)
    row.status = "published"
    db_session.commit()
    after = service.list_packages(db_session, workspace.id)[0]

    assert before.playbooks == [PLAYBOOK] and before.playbooks_published == 0
    assert after.playbooks_published == 1


def test_removing_a_package_keeps_its_playbooks_and_clears_their_package_mark(db_session, workspace_with_playbooks):
    workspace = workspace_with_playbooks
    service.install(db_session, workspace.id, service.parse_manifest(_with_playbook()), actor_id=workspace.user_id)
    db_session.commit()

    ungrouped = service.remove(db_session, workspace.id, "story-kit")
    db_session.commit()

    row = _playbook_entry(db_session, workspace.id)
    assert row is not None and "package" not in row.metadata_json["installedBy"]
    assert ungrouped >= 3  # two workflows and the playbook


# --- updating an installed package from a newer file ----------------------------------------------------------------------------------------

NEW_DEFINITION = {**WORKFLOW_DEFINITION, "actions": [{"kind": "entry", "op": "set_data", "data": {"status": "released"}}]}


def _newer(**changes) -> dict:
    """The kit, a version later: a workflow with new steps, the entry type with a new field, a new select option and a new lookup, a new workflow."""
    data = _manifest(version="3", **changes)
    beat = data["blueprints"][0]["payload"]["schema_json"]
    beat["fields"] += [
        {"key": "note", "label": "Note", "type": "text"},
        {"key": "status", "label": "Status", "type": "select", "options": ["draft", "made"]},
    ]
    beat["children"] = [{"title": "Lines", "entry_type": "line", "field": "beat"}]
    data["blueprints"][1]["payload"]["definition"] = NEW_DEFINITION
    data["blueprints"].append(
        {"kind": "workflow", "slug": "kit-new", "name": "Kit: new", "payload": {"name": "Kit: new", "definition": WORKFLOW_DEFINITION}}
    )
    return data


def _installed(db_session, workspace, older=None):
    service.install(db_session, workspace.id, service.parse_manifest(older or _manifest()), actor_id=workspace.user_id)
    db_session.commit()


def test_an_update_replaces_the_steps_keeps_the_switch_creates_what_is_new_disabled_and_changes_nothing_else(db_session, workspace):
    _installed(db_session, workspace)
    row = next(r for r in _workflows(db_session, workspace.id) if r.slug == "kit-mark-sold")
    row.enabled = True
    db_session.commit()

    result = service.update(db_session, workspace.id, service.parse_manifest(_newer()), actor_id=workspace.user_id)
    db_session.commit()

    status = {(i.kind, i.slug): i.status for i in result.items}
    assert status[("workflow", "kit-mark-sold")] == "updated" and status[("workflow", "kit-other")] == "current"
    assert status[("workflow", "kit-new")] == "created" and status[("entry_type", "beat")] == "updated"
    assert (result.updated, result.current, result.edited) == (2, 1, 0)
    rows = {r.slug: r for r in _workflows(db_session, workspace.id)}
    assert rows["kit-mark-sold"].definition == NEW_DEFINITION and rows["kit-mark-sold"].enabled is True  # replaced, and still on
    assert rows["kit-new"].enabled is False and rows["kit-new"].source_package == "story-kit"
    assert db_session.query(WorkspacePackageModel).filter_by(group_id=workspace.id).one().version == "3"


def _renamed(name="Kit: mark it as sold", **changes):
    data = _manifest(version="3", **changes)
    for blueprint in data["blueprints"]:
        if blueprint["slug"] == "kit-mark-sold":
            blueprint["name"] = blueprint["payload"]["name"] = name
    return data


def _mark_sold(db_session, workspace):
    return next(r for r in _workflows(db_session, workspace.id) if r.slug == "kit-mark-sold")


def test_an_update_that_only_renames_a_workflow_is_not_current_and_asks_before_renaming(db_session, workspace):
    """The steps are the same, the file's name is not: "up to date" would be untrue. Nothing says who changed the name, so it waits to be told."""
    _installed(db_session, workspace)
    _mark_sold(db_session, workspace).enabled = True
    db_session.commit()

    for preview in (True, False):
        held = service.update(db_session, workspace.id, service.parse_manifest(_renamed()), preview_only=preview, actor_id=workspace.user_id)
        db_session.commit()
        item = next(i for i in held.items if i.slug == "kit-mark-sold")
        assert item.status == "edited" and "'Kit: mark it as sold'" in item.detail and "'Kit: mark sold'" in item.detail
        assert next(i for i in held.items if i.slug == "kit-other").status == "current"
        assert (held.edited, held.updated) == (1, 0)
        assert _mark_sold(db_session, workspace).name == "Kit: mark sold"

    for preview in (True, False):
        done = service.update(
            db_session, workspace.id, service.parse_manifest(_renamed()), replace_edits=True, preview_only=preview, actor_id=workspace.user_id
        )
        db_session.commit()
        item = next(i for i in done.items if i.slug == "kit-mark-sold")
        assert item.status == ("update" if preview else "updated") and "renamed from 'Kit: mark sold'" in item.detail
    row = _mark_sold(db_session, workspace)
    assert row.name == "Kit: mark it as sold" and row.definition == WORKFLOW_DEFINITION and row.enabled is True  # the switch and steps are kept

    again = service.update(db_session, workspace.id, service.parse_manifest(_renamed()), actor_id=workspace.user_id)
    assert {i.slug: i.status for i in again.items if i.kind == "workflow"} == {"kit-mark-sold": "current", "kit-other": "current"}


def test_an_update_with_new_steps_and_a_new_name_brings_the_steps_and_says_the_name_waits(db_session, workspace):
    _installed(db_session, workspace)
    newer = _renamed()
    newer["blueprints"][1]["payload"]["definition"] = NEW_DEFINITION

    done = service.update(db_session, workspace.id, service.parse_manifest(newer), actor_id=workspace.user_id)
    db_session.commit()

    item = next(i for i in done.items if i.slug == "kit-mark-sold")
    assert item.status == "updated" and "its name stays 'Kit: mark sold'" in item.detail and "'Kit: mark it as sold'" in item.detail
    row = _mark_sold(db_session, workspace)
    assert (row.name, row.definition) == ("Kit: mark sold", NEW_DEFINITION)

    # the steps now match, so the name is what is left, and it asks like any other change made here
    held = service.update(db_session, workspace.id, service.parse_manifest(newer), actor_id=workspace.user_id)
    assert next(i for i in held.items if i.slug == "kit-mark-sold").status == "edited"
    service.update(db_session, workspace.id, service.parse_manifest(newer), replace_edits=True, actor_id=workspace.user_id)
    db_session.commit()
    assert _mark_sold(db_session, workspace).name == "Kit: mark it as sold"


def test_a_name_given_here_is_held_even_when_the_file_did_not_rename_it(db_session, workspace):
    _installed(db_session, workspace)
    _mark_sold(db_session, workspace).name = "Our sold marker"
    db_session.commit()

    held = service.update(db_session, workspace.id, service.parse_manifest(_manifest(version="3")), actor_id=workspace.user_id)
    db_session.commit()

    assert next(i for i in held.items if i.slug == "kit-mark-sold").status == "edited"
    assert _mark_sold(db_session, workspace).name == "Our sold marker"


def test_a_workflow_edited_in_the_workspace_is_held_with_its_name(db_session, workspace):
    _installed(db_session, workspace)
    _mark_sold(db_session, workspace).definition = {**WORKFLOW_DEFINITION, "actions": []}  # a person's edit
    db_session.commit()
    newer = _renamed()
    newer["blueprints"][1]["payload"]["definition"] = NEW_DEFINITION

    held = service.update(db_session, workspace.id, service.parse_manifest(newer), actor_id=workspace.user_id)
    db_session.commit()
    assert next(i for i in held.items if i.slug == "kit-mark-sold").status == "edited"
    assert _mark_sold(db_session, workspace).name == "Kit: mark sold"

    service.update(db_session, workspace.id, service.parse_manifest(newer), replace_edits=True, actor_id=workspace.user_id)
    db_session.commit()
    row = _mark_sold(db_session, workspace)
    assert (row.name, row.definition) == ("Kit: mark it as sold", NEW_DEFINITION)


def test_a_name_with_a_parameter_in_it_is_compared_as_the_install_made_it(db_session, workspace):
    """An install fills a name's `{{placeholders}}` in; an update must compare with the filled name, and never write the placeholder."""
    older = _manifest()
    named = older["blueprints"][1]
    named["name"] = named["payload"]["name"] = "Kit: mark {{what}}"
    named["parameters"] = [{"key": "what", "label": "What", "required": False, "default": "sold"}]
    _installed(db_session, workspace, older)
    assert _mark_sold(db_session, workspace).name == "Kit: mark sold"

    same = service.update(db_session, workspace.id, service.parse_manifest(older), actor_id=workspace.user_id)
    assert next(i for i in same.items if i.slug == "kit-mark-sold").status == "current"

    older["blueprints"][1]["payload"]["name"] = "Kit: put {{what}} on it"
    service.update(db_session, workspace.id, service.parse_manifest(older), replace_edits=True, actor_id=workspace.user_id)
    db_session.commit()
    assert _mark_sold(db_session, workspace).name == "Kit: put sold on it"


def test_an_update_is_a_preview_first_and_the_preview_leaves_no_trace(db_session, workspace):
    _installed(db_session, workspace)

    result = service.update(db_session, workspace.id, service.parse_manifest(_newer()), preview_only=True, actor_id=workspace.user_id)

    assert {(i.slug, i.status) for i in result.items if i.kind == "workflow"} == {
        ("kit-mark-sold", "update"),
        ("kit-other", "current"),
        ("kit-new", "create"),
    }
    rows = {r.slug: r for r in _workflows(db_session, workspace.id)}
    assert set(rows) == {"kit-mark-sold", "kit-other"} and rows["kit-mark-sold"].definition == WORKFLOW_DEFINITION
    assert db_session.query(WorkspacePackageModel).filter_by(group_id=workspace.id).one().version == "2"


def test_a_workflow_changed_in_the_workspace_is_left_unless_the_update_says_to_replace_changes(db_session, workspace):
    _installed(db_session, workspace)
    row = next(r for r in _workflows(db_session, workspace.id) if r.slug == "kit-mark-sold")
    row.definition = {**WORKFLOW_DEFINITION, "actions": [{"kind": "entry", "op": "set_data", "data": {"status": "mine"}}]}
    db_session.commit()
    newer = service.parse_manifest(_newer())

    held = service.update(db_session, workspace.id, newer, actor_id=workspace.user_id)
    db_session.commit()
    assert {i.slug: i.status for i in held.items}["kit-mark-sold"] == "edited" and held.edited == 1
    assert next(r for r in _workflows(db_session, workspace.id) if r.slug == "kit-mark-sold").definition["actions"][0]["data"] == {"status": "mine"}

    forced = service.update(db_session, workspace.id, newer, replace_edits=True, actor_id=workspace.user_id)
    db_session.commit()
    assert {i.slug: i.status for i in forced.items}["kit-mark-sold"] == "updated"
    assert next(r for r in _workflows(db_session, workspace.id) if r.slug == "kit-mark-sold").definition == NEW_DEFINITION


def test_a_workflow_that_was_patched_by_hand_to_the_same_steps_is_not_an_edit_afterwards(db_session, workspace):
    _installed(db_session, workspace)
    row = next(r for r in _workflows(db_session, workspace.id) if r.slug == "kit-mark-sold")
    row.definition = NEW_DEFINITION  # a live patch that happens to be what the next version says
    db_session.commit()
    assert row.edited_since_install is True

    service.update(db_session, workspace.id, service.parse_manifest(_newer()), actor_id=workspace.user_id)
    db_session.commit()

    row = next(r for r in _workflows(db_session, workspace.id) if r.slug == "kit-mark-sold")
    assert row.definition == NEW_DEFINITION and row.edited_since_install is False  # re-stamped: the next release will not ask to replace it


def test_an_update_never_touches_a_workflow_another_package_or_a_person_made(db_session, workspace):
    _installed(db_session, workspace)
    row = next(r for r in _workflows(db_session, workspace.id) if r.slug == "kit-mark-sold")
    row.source_package = "someone-elses"
    db_session.commit()

    result = service.update(db_session, workspace.id, service.parse_manifest(_newer()), replace_edits=True, actor_id=workspace.user_id)
    db_session.commit()

    item = next(i for i in result.items if i.slug == "kit-mark-sold")
    assert item.status == "exists" and "did not install it" in item.detail
    assert next(r for r in _workflows(db_session, workspace.id) if r.slug == "kit-mark-sold").definition == WORKFLOW_DEFINITION


def test_an_entry_type_only_gains_fields_options_and_lookups_and_keeps_what_the_workspace_changed(db_session, workspace):
    _installed(db_session, workspace)
    beat = db_session.query(EntryTypes).filter_by(group_id=workspace.id, slug="beat").one()
    beat.schema_json = {
        "fields": [
            {"key": "text", "label": "My own label", "type": "text"},
            {"key": "mine", "label": "Mine", "type": "text"},
            {"key": "status", "label": "Status", "type": "select", "options": ["draft"]},
        ],
    }
    db_session.commit()

    result = service.update(db_session, workspace.id, service.parse_manifest(_newer()), actor_id=workspace.user_id)
    db_session.commit()

    db_session.expire_all()
    beat = db_session.query(EntryTypes).filter_by(group_id=workspace.id, slug="beat").one()
    fields = {f["key"]: f for f in beat.schema_json["fields"]}
    assert fields["text"]["label"] == "My own label" and "mine" in fields  # an existing field and an extra one are kept as they are
    assert "note" in fields and fields["status"]["options"] == ["draft", "made"]  # a missing field and a missing option are added
    assert beat.schema_json["children"] == [{"title": "Lines", "entry_type": "line", "field": "beat"}]
    detail = next(i for i in result.items if i.kind == "entry_type").detail
    assert "field note" in detail and "status: option made" in detail and "list Lines" in detail
    again = service.update(db_session, workspace.id, service.parse_manifest(_newer()), actor_id=workspace.user_id)
    assert next(i for i in again.items if i.kind == "entry_type").status == "current"  # and a second update has nothing to add


def test_a_lookup_gains_the_order_the_package_now_names_and_keeps_one_the_workspace_set(db_session, workspace):
    # v1 of a story kit listed its lines by title; the next names script order. A lookup the workspace ordered itself keeps that.
    older = _manifest()
    older["blueprints"][0]["payload"]["schema_json"]["children"] = [
        {"title": "Lines", "entry_type": "line", "field": "beat"},
        {"title": "Takes", "entry_type": "take", "field": "beat", "sort": {"by": "created_at", "direction": "desc"}},
    ]
    _installed(db_session, workspace, older)
    newer = _newer()
    newer["blueprints"][0]["payload"]["schema_json"]["children"] = [
        {"title": "Lines", "entry_type": "line", "field": "beat", "sort": {"by": "order"}},
        {"title": "Takes", "entry_type": "take", "field": "beat", "sort": {"by": "created_at"}},
    ]

    result = service.update(db_session, workspace.id, service.parse_manifest(newer), actor_id=workspace.user_id)
    db_session.commit()

    db_session.expire_all()
    beat = db_session.query(EntryTypes).filter_by(group_id=workspace.id, slug="beat").one()
    assert beat.schema_json["children"] == [
        {"title": "Lines", "entry_type": "line", "field": "beat", "sort": {"by": "order"}},
        {"title": "Takes", "entry_type": "take", "field": "beat", "sort": {"by": "created_at", "direction": "desc"}},
    ]
    assert "list Lines: sort" in next(i for i in result.items if i.kind == "entry_type").detail
    again = service.update(db_session, workspace.id, service.parse_manifest(newer), actor_id=workspace.user_id)
    assert next(i for i in again.items if i.kind == "entry_type").status == "current"


def test_an_update_that_only_names_a_lists_order_is_an_update_not_current(db_session, workspace):
    # Screenplay Studio v188 changes nothing in its types but the order of their lists: the preview and the update must see it.
    older = _manifest()
    older["blueprints"][0]["payload"]["schema_json"]["children"] = [{"title": "Lines", "entry_type": "line", "field": "beat"}]
    _installed(db_session, workspace, older)
    newer = _manifest(version="3")
    newer["blueprints"][0]["payload"]["schema_json"]["children"] = [
        {"title": "Lines", "entry_type": "line", "field": "beat", "sort": {"by": "order"}}
    ]

    def beat_item(result):
        return next(i for i in result.items if i.kind == "entry_type")

    preview = service.update(db_session, workspace.id, service.parse_manifest(newer), preview_only=True, actor_id=workspace.user_id)
    assert beat_item(preview).status == "update"
    db_session.rollback()
    updated = service.update(db_session, workspace.id, service.parse_manifest(newer), actor_id=workspace.user_id)
    db_session.commit()
    assert beat_item(updated).status == "updated" and "list Lines: sort" in beat_item(updated).detail
    db_session.expire_all()
    beat = db_session.query(EntryTypes).filter_by(group_id=workspace.id, slug="beat").one()
    assert beat.schema_json["children"][0]["sort"] == {"by": "order"}
    assert beat_item(service.update(db_session, workspace.id, service.parse_manifest(newer), actor_id=workspace.user_id)).status == "current"


@pytest.mark.parametrize("sort", [{"by": "Not A Key"}, {"by": "number", "direction": "up"}, "newest"])
def test_a_lookup_with_an_order_a_page_cannot_ask_for_is_refused(db_session, workspace, sort):
    bad = _manifest()
    bad["blueprints"][0]["payload"]["schema_json"]["children"] = [{"title": "Lines", "entry_type": "line", "field": "beat", "sort": sort}]
    installed = service.install(db_session, workspace.id, service.parse_manifest(bad), actor_id=workspace.user_id)
    item = next(i for i in installed.items if i.kind == "entry_type")
    assert item.status == "blocked" and "list 'Lines'" in item.detail and "sort is natural" in item.detail
    db_session.rollback()

    _installed(db_session, workspace)
    newer = _newer()
    newer["blueprints"][0]["payload"]["schema_json"]["children"] = [{"title": "Lines", "entry_type": "line", "field": "beat", "sort": sort}]
    updated = service.update(db_session, workspace.id, service.parse_manifest(newer), actor_id=workspace.user_id)
    assert "sort is natural" in next(i for i in updated.items if i.kind == "entry_type").detail
    db_session.expire_all()
    beat = db_session.query(EntryTypes).filter_by(group_id=workspace.id, slug="beat").one()
    assert "children" not in beat.schema_json  # nothing half-applied


def test_an_update_of_a_playbook_the_package_installed_replaces_its_text_and_keeps_its_id(db_session, workspace_with_playbooks):
    workspace = workspace_with_playbooks
    service.install(db_session, workspace.id, service.parse_manifest(_with_playbook()), actor_id=workspace.user_id)
    db_session.commit()
    before = _playbook_entry(db_session, workspace.id)
    first_id = before.id
    newer = _with_playbook(skill_md=_skill() + "\nNewer text.\n")

    previewed = service.update(db_session, workspace.id, service.parse_manifest(newer), preview_only=True, actor_id=workspace.user_id)
    assert next(i for i in previewed.items if i.kind == "playbook").status == "update"
    assert "Newer text" not in json.dumps(_playbook_entry(db_session, workspace.id).data_json)  # a preview only compares

    done = service.update(db_session, workspace.id, service.parse_manifest(newer), actor_id=workspace.user_id)
    db_session.commit()
    row = _playbook_entry(db_session, workspace.id)
    assert next(i for i in done.items if i.kind == "playbook").status == "updated"
    assert row.id == first_id and row.metadata_json["installedBy"]["package"] == "story-kit"
    assert row.metadata_json["importReview"]["source"] == {"kind": "package", "name": "story-kit"}
    again = service.update(db_session, workspace.id, service.parse_manifest(newer), actor_id=workspace.user_id)
    assert next(i for i in again.items if i.kind == "playbook").status == "current"


def test_a_playbook_the_package_did_not_install_is_left_alone_by_an_update(db_session, workspace_with_playbooks):
    workspace = workspace_with_playbooks
    service.install(db_session, workspace.id, service.parse_manifest(_with_playbook()), actor_id=workspace.user_id)
    db_session.commit()
    mine = _playbook_entry(db_session, workspace.id)
    mine.metadata_json = {k: v for k, v in mine.metadata_json.items() if k != "installedBy"}  # imported by hand, not by the package
    db_session.commit()

    result = service.update(db_session, workspace.id, service.parse_manifest(_with_playbook()), preview_only=True, actor_id=workspace.user_id)

    assert next(i for i in result.items if i.kind == "playbook").status == "blocked"


def test_the_update_routes_exist_and_need_a_login(client):
    from marvin.app import app

    paths = {(tuple(sorted(r.methods - {"HEAD", "OPTIONS"})), r.path) for r in api_routes(app) if "/groups/packages" in r.path}
    assert (("POST",), "/api/groups/packages/update") in paths
    assert (("POST",), "/api/groups/packages/update/preview") in paths
    assert client.post("/api/groups/packages/update", json=_manifest()).status_code in (401, 403)
    assert client.post("/api/groups/packages/update/preview", json=_manifest()).status_code in (401, 403)


def test_an_update_adds_a_setting_an_existing_field_lacks_and_never_changes_one_it_has(db_session, workspace):
    _installed(db_session, workspace)
    beat = db_session.query(EntryTypes).filter_by(group_id=workspace.id, slug="beat").one()
    beat.schema_json = {"fields": [{"key": "level", "label": "My own label", "type": "number", "min": 0, "max": 5}]}
    db_session.commit()
    newer = _manifest(version="3")
    newer["blueprints"][0]["payload"]["schema_json"] = {
        "fields": [{"key": "level", "label": "Their label", "type": "number", "min": 0, "max": 1, "slider": True, "step": 0.1}]
    }

    result = service.update(db_session, workspace.id, service.parse_manifest(newer), actor_id=workspace.user_id)
    db_session.commit()

    db_session.expire_all()
    field = db_session.query(EntryTypes).filter_by(group_id=workspace.id, slug="beat").one().schema_json["fields"][0]
    assert field["label"] == "My own label" and field["max"] == 5  # what the workspace set stays
    assert field["slider"] is True and field["step"] == 0.1  # what it lacked is added
    assert "level: slider, step" in next(i for i in result.items if i.kind == "entry_type").detail
    again = service.update(db_session, workspace.id, service.parse_manifest(newer), actor_id=workspace.user_id)
    assert next(i for i in again.items if i.kind == "entry_type").status == "current"
