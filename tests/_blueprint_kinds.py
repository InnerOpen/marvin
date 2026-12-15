"""Fixtures and helpers that several test modules share, first written for ``test_blueprint_kinds``."""

from types import SimpleNamespace

from pytest import fixture

from marvin.db.models.platform.entry_types import EntryTypes
from tests._workspaces import throwaway_workspace


@fixture
def workspace(db_session):
    """A workspace with an `artwork` type (whose `status` is a customised select) and one user."""
    status_field = {"key": "status", "label": "Status", "type": "select", "options": ["available", "sold"]}
    with throwaway_workspace(db_session, "bk") as ws:
        db_session.add(EntryTypes(session=db_session, group_id=ws.gid, name="Artwork", slug="artwork", schema_json={"fields": [status_field]}))
        db_session.commit()
        yield SimpleNamespace(id=ws.gid, user_id=ws.uid, status_field=status_field)
