"""One workspace's entry type repository never writes another workspace's type."""

import uuid

import pytest
from fastapi import HTTPException

from marvin.db.models.groups import Groups
from marvin.db.models.platform import EntryTypes
from marvin.repos.all_repositories import get_repositories


@pytest.mark.parametrize("write", [lambda repo, id: repo.update(id, {"name": "Taken"}), lambda repo, id: repo.delete(id)])
def test_another_workspaces_type_is_not_found(db_session, write):
    groups = []
    for _ in range(2):
        tag = uuid.uuid4().hex[:8]
        group = Groups(session=db_session, name=f"scope-{tag}", slug=f"scope-{tag}")
        db_session.add(group)
        db_session.flush()
        groups.append(group)
    mine, theirs = groups
    etype = EntryTypes(session=db_session, group_id=theirs.id, name="Theirs", slug="theirs")
    db_session.add(etype)
    db_session.commit()
    try:
        with pytest.raises(HTTPException) as refused:
            write(get_repositories(db_session, group_id=mine.id).entry_types, etype.id)
        assert refused.value.status_code == 404
        db_session.expire_all()
        assert db_session.get(EntryTypes, etype.id).name == "Theirs"
    finally:
        db_session.rollback()
        db_session.query(EntryTypes).filter(EntryTypes.group_id == theirs.id).delete()
        db_session.query(Groups).filter(Groups.id.in_([mine.id, theirs.id])).delete()
        db_session.commit()


def test_get_one_takes_the_base_repositorys_arguments(db_session):
    tag = uuid.uuid4().hex[:8]
    group = Groups(session=db_session, name=f"scope-{tag}", slug=f"scope-{tag}")
    db_session.add(group)
    db_session.flush()
    db_session.add(EntryTypes(session=db_session, group_id=group.id, name="Mine", slug="mine"))
    db_session.commit()
    try:
        repo = get_repositories(db_session, group_id=group.id).entry_types
        assert repo.get_one("MINE", key="slug", any_case=True).name == "Mine"
    finally:
        db_session.rollback()
        db_session.query(EntryTypes).filter(EntryTypes.group_id == group.id).delete()
        db_session.query(Groups).filter(Groups.id == group.id).delete()
        db_session.commit()
