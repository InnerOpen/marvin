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
