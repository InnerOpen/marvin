"""An entry created already published meets the type's completeness contract, as a publish does."""

import uuid

import pytest
from fastapi import HTTPException


def test_creating_a_published_entry_that_is_incomplete_is_refused_and_leaves_nothing(db_session):
    from marvin.db.models.groups import Groups
    from marvin.db.models.platform import Entries, EntryTypes
    from marvin.services.entries.entry_service import EntryService

    gid = uuid.uuid4()
    group = Groups(session=db_session, name=f"gate-{gid.hex[:8]}", slug=f"gate-{gid.hex[:8]}")
    group.id = gid
    db_session.add(group)
    db_session.flush()
    et = EntryTypes(
        session=db_session, group_id=gid, name="Pic", slug="pic", schema_json={}, recipe_json={"assets": {"min": 1, "roles": [{"role": "hero"}]}}
    )
    et.id = uuid.uuid4()
    db_session.add(et)
    db_session.commit()
    service = EntryService(db_session, gid)
    try:
        with pytest.raises(HTTPException) as refused:
            service.create({"entry_type_id": et.id, "title": "No picture", "status": "published"})
        assert refused.value.status_code == 422
        assert db_session.query(Entries).filter_by(group_id=gid).count() == 0
    finally:
        db_session.rollback()
        db_session.query(Entries).filter_by(group_id=gid).delete()
        db_session.query(EntryTypes).filter_by(group_id=gid).delete()
        db_session.query(Groups).filter_by(id=gid).delete()
        db_session.commit()


def test_a_record_that_cannot_be_published_is_skipped_and_the_rest_are_stored(monkeypatch):
    from types import SimpleNamespace

    from marvin.services.entries.entry_service import EntryService
    from marvin.services.scheduled_tasks.handlers.integrations import _persist_records

    stored = []

    def create(self, data):
        if data["slug"] == "bad":
            raise HTTPException(status_code=422, detail="incomplete")
        stored.append(data["slug"])

    monkeypatch.setattr(EntryService, "__init__", lambda self, *a, **k: None)
    monkeypatch.setattr(EntryService, "create", create)

    class _Query:
        def __init__(self, found):
            self.found = found

        def filter_by(self, **kw):
            return self

        def first(self):
            return self.found

    session = SimpleNamespace(query=lambda model: _Query(SimpleNamespace(id=1) if getattr(model, "__name__", "") == "EntryTypes" else None))
    outputs = {"records_entry_type": "log", "status": "published", "slug_field": "slug"}

    assert _persist_records(session, "g", outputs, [{"slug": "bad"}, {"slug": "good"}]) == 1
    assert stored == ["good"]
