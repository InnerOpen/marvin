# ruff: noqa: F811 — the site fixtures are imported, not redefined
"""The `record` step (actions/record.py): a workflow reads, changes and attaches private files to a site person's own records, for the
person whose action started the run, and for nobody else.

What must hold: another person's record is "not found" (the website's own answer) for every op and every way of naming it; a run with no
person is refused before anything is read; an approval in between does not change the person; every change is validated as the website
validates it and a refused one leaves the record as it was; an attached file is private (never under the public asset root, downloaded
only by its owner), held to the type's file rules, and never half-written; a dry run changes nothing.
"""

import base64
import hashlib
import io
import logging
import os
import uuid

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from marvin.app import app
from marvin.core.acting import acting_for
from marvin.core.config import get_app_dirs
from marvin.db.models.app_users import AppAccounts, AppFiles, AppRecords
from marvin.db.models.users.roles import WorkspaceRole
from marvin.schemas.group.automation_definition import RecordAction
from marvin.services.app_users import files, private_files, records
from marvin.services.automation import approvals
from marvin.services.automation.actions import AutomationActionError, run_action
from marvin.services.automation.actions.record import NO_PERSON
from marvin.services.automation.authoring import draft_issues
from marvin.services.automation.authz import ROLE_ADMIN, ROLE_EDITOR
from marvin.services.automation.context import event_context
from marvin.services.automation.engine import run_automations_for_event
from marvin.services.automation.recorder import ExecutionRecorder
from tests._workflow_media import _png
from tests.test_app_records import _install, _manifest, _record_cleanup
from tests.test_app_users import _call, _make_account, _sign_in, _user, mailbox, other, site  # noqa: F401

REQUEST = {
    "kind": "record_type",
    "slug": "techpack-request",
    "name": "Techpack request",
    "payload": {
        "name": "Techpack request",
        "schema_json": {
            "fields": [
                {"key": "name", "label": "Name", "type": "text", "required": True},
                {"key": "notes", "label": "Notes", "type": "text"},
                {"key": "pieces", "label": "Pieces", "type": "number"},
                {"key": "picture", "label": "Picture", "type": "asset"},
                {"key": "pictures", "label": "Pictures", "type": "asset-list"},
            ]
        },
        "ownership": {
            "visibility": "private",
            "route": "requests",
            "files": {"types": ["image/*"], "maxSizeMb": 1},
            "limits": {"maxStorageMbPerAccount": 2, "maxRecordBytes": 2000},
        },
    },
}
NOTE = {
    "kind": "record_type",
    "slug": "note",
    "name": "Note",
    "payload": {
        "name": "Note",
        "schema_json": {"fields": [{"key": "name", "label": "Name", "type": "text", "required": True}]},
        "ownership": {"visibility": "private", "route": "notes"},
    },
}
PNG = _png((40, 30))
RUN = "run-1"  # the test runs' correlation id: what a step-made asset's lineage carries


def _people(db, site, mailbox, names=("alice", "bob")):
    site.people = getattr(site, "people", {})
    for name in names:
        _make_account(db, site, mailbox, email=f"{name}@t.test")
        site.people[name] = _sign_in(site, f"{name}@t.test").json()["sessionToken"]
    site.accounts = {n: db.query(AppAccounts).filter_by(workspace_id=site.gid, email=f"{n}@t.test").one().id for n in site.people}


@pytest.fixture
def shop(db_session, site, mailbox, tmp_path, monkeypatch):
    """A site whose techpack-request type takes pictures, with Alice and Bob, and public asset storage in a temporary folder."""
    from marvin.services.storage import provider_factory
    from marvin.services.storage.local_provider import LocalStorageProvider

    store = LocalStorageProvider(root=tmp_path / "public", public_base_url="/assets")
    monkeypatch.setattr(provider_factory, "get_storage_provider", lambda *a, **k: store)
    monkeypatch.setattr(provider_factory, "provider_for", lambda slug: store)
    _install(db_session, site, _manifest(REQUEST, NOTE))
    _people(db_session, site, mailbox)
    site.store, site.public_root = store, tmp_path / "public"
    yield site
    db_session.rollback()
    private_files.remove_workspace_files(db_session, site.gid)
    db_session.commit()
    _record_cleanup(db_session, site)


def _save(site, who, route="requests", **data):
    res = _call(site, "POST", f"/my/{route}", session_token=site.people[who], json={"data": {"name": "Shirt", **data}})
    assert res.status_code == 201, res.text
    return res.json()["id"]


def _get(site, who, rid, route="requests"):
    return _call(site, "GET", f"/my/{route}/{rid}", session_token=site.people[who])


def _upload(site, who, data=PNG, name="mine.png", ctype="image/png", type="techpack-request"):
    h = {"Authorization": f"Bearer {site.token}", "X-App-Session": site.people[who]}
    res = TestClient(app).post(f"/api/app-users/{site.slug}/my/files?type={type}", files={"file": (name, data, ctype)}, headers=h)
    assert res.status_code == 201, res.text
    return res.json()["id"]


def _download(site, who, file_id):
    return _call(site, "GET", f"/my/files/{file_id}", session_token=site.people[who])


def _ctx(site=None, *, account=None, user=None, record=None, event_type="app_record_saved", entity_type="app_record", **doc):
    event = event_context(
        event_type,
        {"record_id": str(record) if record else None, "record_type": "techpack-request", **doc},
        entity_id=record,
        entity_type=entity_type if record else None,
        user_id=user,
        app_account_id=account,
        correlation_id=RUN,
    )
    return {"event": event, "previous": {}, "steps": {}, "depth": 0}


def _step(db, site, step: dict, ctx: dict, *, dry_run=False, role=ROLE_ADMIN):
    out = run_action(db, site.gid, {"kind": "record", **step}, ctx, authorizer_role=role, dry_run=dry_run)
    db.expire_all()
    return out


def _alice(site, rid=None, **kw):
    return _ctx(site, account=site.accounts["alice"], record=rid, **kw)


def _record(db, rid) -> AppRecords:
    db.expire_all()
    return db.get(AppRecords, uuid.UUID(str(rid)))


def _asset(db, site, name="edited", data=PNG, mime="image/png", made_in=RUN):
    """A workflow-made asset (its lineage names the run, `made_in`; None: a plain upload): its bytes in the workspace's public storage."""
    from marvin.db.models.platform.assets import Assets

    slug = f"{name}-{uuid.uuid4().hex[:6]}"
    key = f"{site.gid}/{slug}.png"
    site.store.put(storage_key=key, file_data=io.BytesIO(data), content_type=mime)
    row = Assets(
        session=db, group_id=site.gid, slug=slug, name=name, original_filename=f"{name}.png", filename=f"{name}.png", extension="png",
        file_size=len(data), mime_type=mime, asset_type="image" if mime.startswith("image/") else "document",
        checksum=hashlib.sha256(data).hexdigest(), storage_provider="local", storage_key=key, uploaded_by=site.uid,
        metadata_json={"correlation_id": made_in} if made_in else None,
    )  # fmt: skip
    db.add(row)
    db.commit()
    return row


def _made(ctx: dict, *assets) -> dict:
    """The run's context after an earlier step (`edit`) made these assets, as an image step's output names them."""
    images = [{"asset": {"id": str(a.id), "slug": a.slug}} for a in assets]
    return {**ctx, "steps": {**ctx.get("steps", {}), "edit": {"output": {"images": images}}}}


EDITED = "${steps.edit.output.images.0.asset.id}"


def _private_bytes(site) -> list:
    folder = private_files.root() / str(site.gid)
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


# --- read and update ---------------------------------------------------------------------------------------------------------


def test_read_gives_the_triggering_records_fields(db_session, shop):
    rid = _save(shop, "alice", notes="Long sleeves", pieces=3)
    out = _step(db_session, shop, {"op": "read"}, _alice(shop, rid))
    assert out["record_id"] == rid and out["type"] == "techpack-request"
    assert out["data"] == {"name": "Shirt", "notes": "Long sleeves", "pieces": 3} and isinstance(out["updated_at"], str)


def test_update_merges_fields_checks_them_and_the_website_shows_the_change(db_session, shop):
    rid = _save(shop, "alice", notes="Long sleeves", pieces=3)
    out = _step(db_session, shop, {"op": "update", "data": {"notes": "Short sleeves, ${event.record_type}"}}, _alice(shop, rid))
    assert out["changed"] == ["notes"] and out["data"] == {"name": "Shirt", "notes": "Short sleeves, techpack-request", "pieces": 3}
    assert _get(shop, "alice", rid).json()["data"]["notes"] == "Short sleeves, techpack-request"
    again = _step(db_session, shop, {"op": "update", "data": {"notes": "Short sleeves, techpack-request"}}, _alice(shop, rid))
    assert again["changed"] == []  # nothing to change: nothing written


def test_a_value_that_resolves_to_nothing_never_removes_a_field(db_session, shop):
    rid = _save(shop, "alice", notes="Keep me", pieces=3)
    out = _step(db_session, shop, {"op": "update", "data": {"notes": "${event.nothing_here}", "pieces": 4}}, _alice(shop, rid))
    assert out["changed"] == ["pieces"] and _record(db_session, rid).data_json["notes"] == "Keep me"


def test_an_empty_list_never_clears_a_file_field_or_deletes_files(db_session, shop):
    rid = _save(shop, "alice")
    first, second = _upload(shop, "alice"), _upload(shop, "alice", data=_png((7, 7)))
    _step(
        db_session,
        shop,
        {"op": "update", "data": {"pictures": [first, second], "picture": _upload(shop, "alice", data=_png((6, 6)))}},
        _alice(shop, rid),
    )
    before = dict(_record(db_session, rid).data_json)
    ctx = {**_alice(shop, rid), "steps": {"x": {"output": {"none": [], "nothing": {}}}}}
    for patch in ({"pictures": []}, {"pictures": "${steps.x.output.none}"}, {"picture": "${steps.x.output.nothing}"}):
        with pytest.raises(AutomationActionError, match="resolved to empty"):
            _step(db_session, shop, {"op": "update", "data": patch}, ctx)
    assert _record(db_session, rid).data_json == before
    for fid in (first, second, before["picture"]):
        assert str(db_session.get(AppFiles, uuid.UUID(fid)).record_id) == rid and private_files.path_of(shop.gid, fid) is not None


def test_another_record_of_the_same_person_by_id_and_a_type_check(db_session, shop):
    first, second = _save(shop, "alice", notes="one"), _save(shop, "alice", notes="two")
    out = _step(db_session, shop, {"op": "update", "record": second, "type": "techpack-request", "data": {"pieces": 9}}, _alice(shop, first))
    assert (
        out["record_id"] == second and _record(db_session, second).data_json["pieces"] == 9 and "pieces" not in _record(db_session, first).data_json
    )
    with pytest.raises(AutomationActionError, match="record read: Record not found."):
        _step(db_session, shop, {"op": "read", "record": second, "type": "note"}, _alice(shop, first))  # a record of another type


# --- only the triggering person ---------------------------------------------------------------------------------------------


@pytest.fixture
def elsewhere(db_session, other, mailbox):
    """Another workspace with the same type and a person of its own who has a record."""
    _install(db_session, other, _manifest(REQUEST, NOTE))
    _people(db_session, other, mailbox, names=("carol",))
    other.rid = _save(other, "carol", notes="Carol's")
    yield other
    _record_cleanup(db_session, other)


OPS = {
    "read": {"op": "read"},
    "update": {"op": "update", "data": {"notes": "taken"}},
    "attach_file": {"op": "attach_file", "field": "picture", "image_b64": base64.b64encode(PNG).decode(), "content_type": "image/png"},
}


@pytest.mark.parametrize("op", sorted(OPS))
def test_another_persons_record_is_not_found_whichever_way_it_is_named(db_session, shop, elsewhere, op):
    mine, bobs = _save(shop, "alice", notes="Alice's"), _save(shop, "bob", notes="Bob's")
    cases = {
        "bob's record by id": ({"record": bobs}, _alice(shop, mine)),
        "a template that resolves to bob's id": ({"record": "${event.other_id}"}, _alice(shop, mine, other_id=bobs)),
        "bob's record as the event's record": ({}, _alice(shop, bobs)),
        "another workspace's record": ({"record": elsewhere.rid}, _alice(shop, mine)),
        "a made-up id": ({"record": str(uuid.uuid4())}, _alice(shop, mine)),
        "a malformed id": ({"record": "not-an-id"}, _alice(shop, mine)),
    }
    for why, (naming, ctx) in cases.items():
        with pytest.raises(AutomationActionError) as refused:
            _step(db_session, shop, {**OPS[op], **naming}, ctx)
        assert str(refused.value) == f"record {op}: Record not found.", why  # the same words for all: nothing says it exists
    assert _record(db_session, bobs).data_json == {"name": "Shirt", "notes": "Bob's"}
    assert _record(db_session, elsewhere.rid).data_json == {"name": "Shirt", "notes": "Carol's"}
    assert db_session.query(AppFiles).filter(AppFiles.workspace_id.in_([shop.gid, elsewhere.gid])).count() == 0
    assert _private_bytes(shop) == [] and _private_bytes(elsewhere) == []


def test_bob_never_sees_alices_record_through_a_workflow_of_his_own_run(db_session, shop):
    mine = _save(shop, "alice", notes="private")
    bobs = _save(shop, "bob")
    with pytest.raises(AutomationActionError, match="Record not found"):
        _step(db_session, shop, {"op": "read", "record": mine}, _ctx(shop, account=shop.accounts["bob"], record=bobs))


def _no_reads(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("read before the person was known")

    for name in ("get_record", "type_for", "check_change"):
        monkeypatch.setattr(records, name, refuse)
    monkeypatch.setattr(files, "store", refuse)


@pytest.mark.parametrize("op", sorted(OPS))
def test_a_run_with_no_person_is_refused_before_anything_is_read(db_session, shop, monkeypatch, op):
    rid = _save(shop, "alice")
    member = _user(db_session, "editor@t.test", member_of=[shop.gid], role=WorkspaceRole.EDITOR, ws=shop)
    _no_reads(monkeypatch)
    no_person = {
        "a manual run": {"event": {}, "previous": {}, "depth": 0},
        "an event nobody caused": _ctx(shop, record=rid),
        "an entry event by a member": _ctx(shop, user=member, record=rid, event_type="entry_published", entity_type="entry"),
        "an entry event Alice's action set off": _ctx(
            shop, account=shop.accounts["alice"], record=rid, event_type="entry_published", entity_type="entry"
        ),
        "a payload that names a person": {
            "event": event_context(
                "incoming_webhook",
                {
                    "app_account_id": str(shop.accounts["alice"]),
                    "user_id": str(member),
                    "event_type": "app_record_saved",
                    "entity_type": "app_record",
                    "entity_id": rid,
                    "actor_kind": "account",
                },
            ),
            "previous": {},
            "depth": 0,
        },
        "a site event whose user is an admin": _ctx(
            shop, user=member, record=rid, event_type="app_account_status_changed", entity_type="app_account"
        ),
    }
    for why, ctx in no_person.items():
        with pytest.raises(AutomationActionError) as refused:
            _step(db_session, shop, {**OPS[op], "record": rid}, ctx)
        assert str(refused.value) == NO_PERSON, why


def test_a_person_who_is_gone_disabled_or_of_another_workspace_is_refused(db_session, shop, elsewhere, monkeypatch):
    rid = _save(shop, "alice")
    _no_reads(monkeypatch)
    account = db_session.get(AppAccounts, shop.accounts["bob"])
    account.status = "disabled"
    db_session.commit()
    for who in (shop.accounts["bob"], elsewhere.accounts["carol"], uuid.uuid4()):
        with pytest.raises(AutomationActionError, match="no longer has an active account"):
            _step(db_session, shop, {"op": "read", "record": rid}, _ctx(shop, account=who, record=rid))


def test_the_ambient_person_must_be_the_events(db_session, shop):
    rid = _save(shop, "alice")
    with acting_for(shop.accounts["bob"]), pytest.raises(AutomationActionError, match="two different people"):
        _step(db_session, shop, {"op": "read"}, _alice(shop, rid))


def test_a_member_using_the_site_is_the_person_of_their_own_records_events(db_session, shop):
    member = _user(db_session, "mem@t.test", member_of=[shop.gid], role=WorkspaceRole.EDITOR, ws=shop)
    shop.people["mem"] = _sign_in(shop, "mem@t.test").json()["sessionToken"]
    theirs, alices = _save(shop, "mem", notes="mine"), _save(shop, "alice")
    ctx = _ctx(shop, user=member, record=theirs)
    assert _step(db_session, shop, {"op": "update", "data": {"pieces": 2}}, ctx)["changed"] == ["pieces"]
    assert _get(shop, "mem", theirs).json()["data"]["pieces"] == 2
    with pytest.raises(AutomationActionError, match="Record not found"):
        _step(db_session, shop, {"op": "read", "record": alices}, ctx)
    from marvin.db.models.users.workspace_members import WorkspaceMembers

    db_session.query(WorkspaceMembers).filter_by(user_id=member, group_id=shop.gid).delete()
    db_session.commit()
    with pytest.raises(AutomationActionError, match="no longer has an active account or membership"):
        _step(db_session, shop, {"op": "read"}, ctx)


def test_the_author_must_be_an_admin(db_session, shop):
    rid = _save(shop, "alice")
    with pytest.raises(AutomationActionError):
        _step(db_session, shop, {"op": "read"}, _alice(shop, rid), role=ROLE_EDITOR)


# --- validated as the website validates ---------------------------------------------------------------------------------------


def test_a_refused_change_leaves_the_record_as_it_was(db_session, shop):
    rid = _save(shop, "alice", notes="as it was", pieces=1)
    bobs_file = _upload(shop, "bob")
    before = _record(db_session, rid)
    data, size = dict(before.data_json), before.size_bytes
    refusals = {
        "an unknown key": ({"colour": "red"}, "Not a field of this record: colour"),
        "a value of the wrong kind": ({"pieces": "many"}, "record update"),
        "a file that is not the person's own": ({"picture": bobs_file}, "not yours or is already used"),
        "a file id that is not an id": ({"picture": "nope"}, "not valid"),
        "a record over its size": ({"notes": "x" * 2500}, "at most 2000 bytes"),
    }
    for why, (patch, said) in refusals.items():
        with pytest.raises(AutomationActionError, match=said):
            _step(db_session, shop, {"op": "update", "data": patch}, _alice(shop, rid))
        row = _record(db_session, rid)
        assert (row.data_json, row.size_bytes) == (data, size), why
    assert db_session.get(AppFiles, uuid.UUID(bobs_file)).record_id is None  # Bob's file was not taken


def test_a_persons_own_file_can_be_named(db_session, shop):
    rid = _save(shop, "alice")
    fid = _upload(shop, "alice")
    assert _step(db_session, shop, {"op": "update", "data": {"picture": fid.upper()}}, _alice(shop, rid))["changed"] == ["picture"]
    assert str(db_session.get(AppFiles, uuid.UUID(fid)).record_id) == rid


# --- attach_file: private, and held to the type's file rules --------------------------------------------------------------------


def test_an_attached_asset_is_a_private_copy_only_its_owner_can_download(db_session, shop):
    rid = _save(shop, "alice")
    asset = _asset(db_session, shop)
    snapshot = (asset.storage_key, asset.checksum, asset.file_size, asset.public_url, asset.trashed_at)
    out = _step(db_session, shop, {"op": "attach_file", "source": EDITED, "field": "picture"}, _made(_alice(shop, rid), asset))

    assert out == {
        "file_id": out["file_id"], "name": "edited.png", "size_bytes": len(PNG), "content_type": "image/png", "record_id": rid,
        "field": "picture", "created": True,
    }  # fmt: skip
    fid = out["file_id"]
    made = db_session.get(AppFiles, uuid.UUID(fid))
    assert (made.owner_account_id, made.owner_user_id, made.workspace_id, str(made.record_id)) == (shop.accounts["alice"], None, shop.gid, rid)
    assert _get(shop, "alice", rid).json()["data"]["picture"] == fid

    path = private_files.path_of(shop.gid, fid)
    assert path is not None and path.read_bytes() == PNG
    for public in (get_app_dirs().ASSETS_DIR, shop.public_root):
        assert not os.path.normpath(path).startswith(os.path.normpath(public) + os.sep)
    assert not any(fid in p.name for p in shop.public_root.rglob("*"))
    http = TestClient(app)
    for url in (f"/assets/{shop.gid}/{fid}", f"/assets/app_private/{shop.gid}/{fid}"):
        assert http.get(url).status_code in (400, 404), url

    got = _download(shop, "alice", fid)
    assert got.status_code == 200 and got.content == PNG and got.headers["content-disposition"].startswith("attachment")
    assert _download(shop, "bob", fid).status_code == 404

    db_session.expire_all()
    asset = db_session.get(type(asset), asset.id)
    assert (asset.storage_key, asset.checksum, asset.file_size, asset.public_url, asset.trashed_at) == snapshot  # the original stays
    assert shop.store.get(asset.storage_key) is not None


def test_a_list_field_adds_the_file_and_the_same_bytes_twice_are_kept_once(db_session, shop):
    rid = _save(shop, "alice")
    made, second = _asset(db_session, shop), _asset(db_session, shop, "second", _png((10, 10)))
    ctx = _made(_alice(shop, rid), made, second)
    step = {"op": "attach_file", "source": made.id.hex, "field": "pictures"}  # any spelling of the made asset's id or slug
    first = _step(db_session, shop, step, ctx)
    again = _step(db_session, shop, step, ctx)  # the same event handled twice
    assert again["file_id"] == first["file_id"] and again["created"] is False
    other = _step(db_session, shop, {**step, "source": second.slug}, ctx)
    assert _record(db_session, rid).data_json["pictures"] == [first["file_id"], other["file_id"]]


def test_a_single_file_field_takes_the_new_file_in_place_of_the_old(db_session, shop):
    rid = _save(shop, "alice")
    first, second = _asset(db_session, shop), _asset(db_session, shop, "b", _png((9, 9)))
    old = _step(db_session, shop, {"op": "attach_file", "source": EDITED, "field": "picture"}, _made(_alice(shop, rid), first))
    new = _step(db_session, shop, {"op": "attach_file", "source": EDITED, "field": "picture"}, _made(_alice(shop, rid), second))
    assert _record(db_session, rid).data_json["picture"] == new["file_id"]
    assert db_session.get(AppFiles, uuid.UUID(old["file_id"])) is None and private_files.path_of(shop.gid, old["file_id"]) is None


def test_image_bytes_from_an_earlier_step(db_session, shop):
    rid = _save(shop, "alice")
    ctx = {**_alice(shop, rid), "steps": {"edit": {"output": {"image_b64": base64.b64encode(PNG).decode(), "mime": "image/png"}}}}
    step = {"op": "attach_file", "image_b64": "${steps.edit.output.image_b64}", "content_type": "${steps.edit.output.mime}", "field": "picture"}
    out = _step(db_session, shop, {**step, "name": "techpack.png"}, ctx)
    assert (out["name"], out["content_type"], out["size_bytes"]) == ("techpack.png", "image/png", len(PNG))
    assert _download(shop, "alice", out["file_id"]).content == PNG
    uri = f"data:image/png;base64,{base64.b64encode(_png((5, 5))).decode()}"
    listed = _step(db_session, shop, {"op": "attach_file", "image_b64": uri, "field": "pictures"}, _alice(shop, rid))
    assert listed["content_type"] == "image/png" and listed["name"] == "image.png"
    with pytest.raises(AutomationActionError, match="not valid base64"):
        _step(db_session, shop, {"op": "attach_file", "image_b64": "%%%", "content_type": "image/png", "field": "pictures"}, _alice(shop, rid))


def test_attach_file_is_held_to_the_types_file_rules(db_session, shop, monkeypatch):
    rid, note = _save(shop, "alice"), _save(shop, "alice", route="notes")
    b64 = {"content_type": "image/png", "field": "picture"}
    pdf = _asset(db_session, shop, "doc", b"%PDF-1.4 x", "application/pdf")
    refusals = {
        "a type the record does not take": (
            {"field": "picture", "source": pdf.slug},
            rid,
            "not accepted here",
        ),
        "over the type's size": ({**b64, "image_b64": base64.b64encode(b"x" * (1024 * 1024 + 1)).decode()}, rid, "at most 1 MB"),
        "a field that takes no files": ({**b64, "image_b64": base64.b64encode(PNG).decode(), "field": "notes"}, rid, "not a file field"),
        "a type that takes no files": ({**b64, "image_b64": base64.b64encode(PNG).decode(), "field": "name"}, note, "does not take files"),
    }
    for why, (step, record, said) in refusals.items():
        with pytest.raises(AutomationActionError, match=said):
            _step(db_session, shop, {"op": "attach_file", "record": record, **step}, _made(_alice(shop, rid), pdf))
        assert db_session.query(AppFiles).filter_by(workspace_id=shop.gid).count() == 0 and _private_bytes(shop) == [], why
    assert "picture" not in _record(db_session, rid).data_json


def test_attach_file_respects_the_persons_file_space_and_file_count(db_session, shop, monkeypatch):
    rid = _save(shop, "alice")
    big = b"\x89PNG" + b"x" * (1024 * 1024 - 200)
    _upload(shop, "alice", data=big)
    _upload(shop, "alice", data=big)  # most of Alice's 2 MB
    before = set(_private_bytes(shop))
    step = {"op": "attach_file", "image_b64": base64.b64encode(big).decode(), "content_type": "image/png", "field": "picture"}
    with pytest.raises(AutomationActionError, match="file space"):
        _step(db_session, shop, step, _alice(shop, rid))
    monkeypatch.setattr(files, "MAX_FILES_PER_ACCOUNT", 2)
    with pytest.raises(AutomationActionError, match="at most 2 files"):
        _step(db_session, shop, {**step, "image_b64": base64.b64encode(PNG).decode()}, _alice(shop, rid))
    assert set(_private_bytes(shop)) == before and db_session.query(AppFiles).filter_by(workspace_id=shop.gid).count() == 2


def test_a_failure_after_the_bytes_are_written_leaves_no_file_and_no_bytes(db_session, shop, monkeypatch, caplog):
    rid = _save(shop, "alice", notes="y" * 1950)  # the file's id would take the record past its 2000 bytes
    step = {"op": "attach_file", "image_b64": base64.b64encode(PNG).decode(), "content_type": "image/png", "field": "picture"}
    with pytest.raises(AutomationActionError, match="at most 2000 bytes"):
        _step(db_session, shop, step, _alice(shop, rid))
    assert db_session.query(AppFiles).filter_by(workspace_id=shop.gid).count() == 0 and _private_bytes(shop) == []
    assert "picture" not in _record(db_session, rid).data_json

    small = _save(shop, "alice")

    def broken(*a, **k):
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(records, "apply_change", broken)
    with caplog.at_level(logging.ERROR, logger="marvin.services.automation.actions.record"), pytest.raises(AutomationActionError) as failed:
        _step(db_session, shop, step, _alice(shop, small))
    assert str(failed.value) == "record attach_file: failed unexpectedly; see the server log"  # the detail stays in the log
    assert "disk on fire" not in str(failed.value) and "disk on fire" in caplog.text
    assert db_session.query(AppFiles).filter_by(workspace_id=shop.gid).count() == 0 and _private_bytes(shop) == []


def test_source_must_be_an_asset_an_earlier_step_of_this_run_made(db_session, shop):
    """A site person can fill a field the author templated into `source`: only a library asset this run made is copied, whatever
    else the field names (an Ask file, a draft Playbook's file, any other upload), and the refusal says nothing about why."""
    ask, playbook, library = _asset(db_session, shop, "ask"), _asset(db_session, shop, "playbook"), _asset(db_session, shop, "upload", made_in=None)
    earlier = _asset(db_session, shop, "another-run", made_in="run-0")  # this workflow made it, in another person's run
    ask.scope, playbook.scope = "ask", "playbook"
    db_session.commit()
    rid = _save(shop, "alice", notes=library.slug)
    from_field = {"op": "attach_file", "source": "${steps.request.output.data.notes}", "field": "picture"}
    cases = {
        "an Ask file, even one a step named": ({"source": EDITED}, _made(_alice(shop, rid), ask)),
        "a draft Playbook's file, even one a step named": ({"source": EDITED}, _made(_alice(shop, rid), playbook)),
        "a library upload named by the record's own field": (
            {},
            {**_alice(shop, rid), "steps": {"request": {"output": {"data": {"notes": library.slug}}}}},
        ),
        "a library upload by slug, no step made it": ({"source": library.slug}, _alice(shop, rid)),
        "an asset that does not exist": ({"source": str(uuid.uuid4())}, _alice(shop, rid)),
        "a plain upload whose id a step names": ({"source": EDITED}, _made(_alice(shop, rid), library)),
        "another run's asset whose id the person typed (a read step echoes it)": (
            {"source": "${steps.request.output.data.notes}"},
            {**_alice(shop, rid), "steps": {"request": {"output": {"data": {"notes": str(earlier.id)}}}}},
        ),
    }
    for why, (naming, ctx) in cases.items():
        with pytest.raises(AutomationActionError) as refused:
            _step(db_session, shop, {**from_field, **naming}, ctx)
        assert str(refused.value) == "record attach_file: Asset not found.", why
    assert db_session.query(AppFiles).filter_by(workspace_id=shop.gid).count() == 0 and _private_bytes(shop) == []
    made = _step(db_session, shop, {**from_field, "source": EDITED}, _made(_alice(shop, rid), _asset(db_session, shop, "this-run")))
    assert made["created"] is True  # a library asset a step of this run made


# --- a dry run changes nothing --------------------------------------------------------------------------------------------------


def test_a_dry_run_resolves_and_checks_but_writes_nothing(db_session, shop):
    rid = _save(shop, "alice", notes="secret notes")
    asset = _asset(db_session, shop)
    before = _record(db_session, rid)
    data, size = dict(before.data_json), before.size_bytes

    read = _step(db_session, shop, {"op": "read"}, _alice(shop, rid), dry_run=True)
    assert read["dry_run"] is True and read["fields"] == ["name", "notes"] and "secret notes" not in str(read)
    update = _step(db_session, shop, {"op": "update", "data": {"notes": "changed"}}, _alice(shop, rid), dry_run=True)
    assert update["would_merge"] == {"notes": "changed"}
    with pytest.raises(AutomationActionError, match="Not a field"):
        _step(db_session, shop, {"op": "update", "data": {"colour": "red"}}, _alice(shop, rid), dry_run=True)
    attach = _step(db_session, shop, {"op": "attach_file", "source": EDITED, "field": "picture"}, _made(_alice(shop, rid), asset), dry_run=True)
    assert (attach["dry_run"], attach["size_bytes"], attach["content_type"]) == (True, len(PNG), "image/png")
    later = _step(
        db_session, shop, {"op": "attach_file", "source": "${steps.edit.output.asset.id}", "field": "picture"}, _alice(shop, rid), dry_run=True
    )
    assert later["note"] == "the file comes from an earlier step"
    with pytest.raises(AutomationActionError, match="Record not found"):
        _step(db_session, shop, {"op": "read", "record": _save(shop, "bob")}, _alice(shop, rid), dry_run=True)

    row = _record(db_session, rid)
    assert (row.data_json, row.size_bytes) == (data, size)
    assert db_session.query(AppFiles).filter_by(workspace_id=shop.gid).count() == 0 and _private_bytes(shop) == []


# --- through the engine: after an approval, and from the website's own save -----------------------------------------------------


def _workflow(db, site, actions: list, slug="techpack"):
    from marvin.db.models.groups.automations import WorkspaceAutomationModel

    definition = {"trigger": {"type": "event", "event": "app_record_saved"}, "actions": actions}
    assert draft_issues(db, site.gid, definition) == []
    # created_by unset: an owner's workflow (authz.resolve_authorizer_role); the step needs an admin author
    row = WorkspaceAutomationModel(session=db, group_id=site.gid, name=slug, slug=slug, enabled=True, definition=definition)
    db.add(row)
    db.commit()
    return row


def _runs(db, site, row):
    from marvin.db.models.groups.automation_executions import AutomationExecutionModel

    rows = db.query(AutomationExecutionModel).filter_by(group_id=site.gid, automation_id=row.id).all()
    return sorted(rows, key=lambda r: (r.started_at, r.retry_of_id is not None))


APPROVED = {"field": "steps.ok.output.decision", "op": "eq", "value": "approved"}


def test_after_an_approval_the_run_is_still_for_the_person_who_saved(db_session, shop, monkeypatch):
    from marvin.services.event_bus_service.event_bus_service import EventBusService

    monkeypatch.setattr(EventBusService, "dispatch", lambda self, *a, **kw: None)  # the engine's own events go nowhere
    asset = _asset(db_session, shop)
    workflow = _workflow(
        db_session,
        shop,
        [
            {"kind": "media", "id": "made", "op": "resize", "source": asset.slug, "width": 20},  # a picture this run makes
            {"kind": "approval", "id": "ok", "message": "Send the techpack picture?"},
            {"kind": "record", "op": "update", "data": {"notes": "Approved by the studio"}, "when": APPROVED},
            {"kind": "record", "op": "attach_file", "source": "${steps.made.output.asset.id}", "field": "picture", "when": APPROVED},
        ],
    )
    mine, bobs = _save(shop, "alice"), _save(shop, "bob", notes="Bob's")
    ctx = event_context(
        "app_record_saved", {"record_id": mine}, entity_id=mine, entity_type="app_record", app_account_id=shop.accounts["alice"], correlation_id="c1"
    )
    with acting_for(shop.accounts["alice"]):
        run_automations_for_event(db_session, shop.gid, ctx, recorder=ExecutionRecorder(db_session, shop.gid))
    db_session.expire_all()
    (parked,) = _runs(db_session, shop, workflow)
    assert parked.status == "waiting" and "notes" not in _record(db_session, mine).data_json

    (waiting,) = approvals.pending(db_session, shop.gid, ROLE_EDITOR)
    decider = _user(db_session, "studio@t.test", member_of=[shop.gid], role=WorkspaceRole.EDITOR, ws=shop)  # someone else decides
    approvals.decide(db_session, shop.gid, waiting.id, "approve", user_id=decider, role=ROLE_EDITOR)

    db_session.expire_all()
    parked, resumed = _runs(db_session, shop, workflow)
    assert resumed.status == "success", [(a.status, a.error) for a in resumed.actions]
    assert resumed.app_account_id == shop.accounts["alice"]  # the person is still Alice
    row = _record(db_session, mine)
    assert row.data_json["notes"] == "Approved by the studio"
    fid = row.data_json["picture"]
    kept = db_session.get(AppFiles, uuid.UUID(fid))
    made = db_session.get(type(asset), uuid.UUID(parked.actions[0].output_snapshot["asset"]["id"]))
    assert made.id != asset.id and kept.owner_account_id == shop.accounts["alice"] and kept.size_bytes == made.file_size
    got = _download(shop, "alice", fid)
    assert got.status_code == 200 and Image.open(io.BytesIO(got.content)).size[0] == 20  # the picture the run made, not the original
    assert _download(shop, "bob", fid).status_code == 404
    assert _record(db_session, bobs).data_json == {"name": "Shirt", "notes": "Bob's"}


def test_a_refused_change_in_a_live_run_is_recorded_as_a_failure_and_changes_nothing(db_session, shop, monkeypatch):
    from marvin.services.event_bus_service.event_bus_service import EventBusService

    monkeypatch.setattr(EventBusService, "dispatch", lambda self, *a, **kw: None)
    workflow = _workflow(db_session, shop, [{"kind": "record", "op": "update", "data": {"colour": "red"}}])
    rid = _save(shop, "alice", notes="as it was")
    before = _record(db_session, rid)
    data, size = dict(before.data_json), before.size_bytes
    ctx = event_context("app_record_saved", {"record_id": rid}, entity_id=rid, entity_type="app_record", app_account_id=shop.accounts["alice"])
    with acting_for(shop.accounts["alice"]):
        run_automations_for_event(db_session, shop.gid, ctx, recorder=ExecutionRecorder(db_session, shop.gid))
    db_session.expire_all()
    (run,) = _runs(db_session, shop, workflow)
    assert run.status == "failed" and "Not a field of this record: colour" in (run.actions[0].error or "")
    row = _record(db_session, rid)
    assert (row.data_json, row.size_bytes) == (data, size)


def test_the_websites_own_save_starts_a_run_for_that_person(db_session, shop):
    workflow = _workflow(db_session, shop, [{"kind": "record", "op": "update", "data": {"notes": "Received"}}])
    rid = _save(shop, "alice")  # the save's app_record_saved reaches the engine as a real event
    db_session.expire_all()
    (run,) = _runs(db_session, shop, workflow)
    assert run.status == "success" and run.app_account_id == shop.accounts["alice"]
    assert _get(shop, "alice", rid).json()["data"]["notes"] == "Received"


# --- drafting -----------------------------------------------------------------------------------------------------------------


def _draft(db, site, trigger, step):
    return draft_issues(db, site.gid, {"trigger": trigger, "actions": [{"kind": "record", **step}]})


def test_drafting_a_record_step_says_what_is_wrong(db_session, shop):
    saved = {"type": "event", "event": "app_record_saved"}
    assert _draft(db_session, shop, saved, {"op": "read"}) == []
    cases = [
        (saved, {}, "a record step needs op"),
        (saved, {"op": "read", "data": {"a": 1}}, "data goes with op update only"),
        (saved, {"op": "update"}, "update needs `data`"),
        (saved, {"op": "attach_file", "source": "x"}, "attach_file needs `field`"),
        (saved, {"op": "attach_file", "field": "picture"}, "`source` (an asset) or `image_b64`"),
        ({"type": "manual"}, {"op": "read"}, "this trigger has none"),
        ({"type": "event", "event": "entry_published"}, {"op": "read"}, "this trigger has none"),
        ({"type": "event", "event": "app_file_uploaded"}, {"op": "read"}, "name one with `record`"),
    ]
    for trigger, step, said in cases:
        issues = _draft(db_session, shop, trigger, step)
        assert any(said in i["message"] for i in issues), (step, issues)
    assert _draft(db_session, shop, {"type": "event", "event": "app_file_uploaded"}, {"op": "read", "record": "${event.other}"}) == []


def test_there_is_no_way_to_make_anything_public():
    assert not {"visibility", "public", "public_url"} & set(RecordAction.model_fields)
