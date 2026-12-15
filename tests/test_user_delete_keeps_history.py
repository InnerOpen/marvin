"""Deleting a user keeps what they made, with no author (audit S09-01).

`assets.uploaded_by`, `resources.created_by`, `api_clients.created_by` and `long_live_tokens.created_by` are ON DELETE SET NULL
foreign keys, and `event_log.user_id` is a plain one; the first four were NOT NULL, so the database could not do what the key
said and the delete failed ("NOT NULL constraint failed"), and the event_log key blocked it outright. An admin could remove only
accounts that had never done anything.
"""

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from marvin.app import app
from marvin.core.security import create_access_token
from marvin.db.models.groups import Groups
from marvin.db.models.platform.api_clients import APIClients
from marvin.db.models.platform.assets import Assets
from marvin.db.models.platform.event_log import EventLogModel
from marvin.db.models.platform.resources import Resources
from marvin.db.models.users.users import LongLiveToken, Users


def _user(db_session, group_id, name, marker, *, super_admin=False):
    uid = uuid.uuid4()
    db_session.execute(
        Users.__table__.insert().values(
            id=uid,
            group_id=group_id,
            username=f"udh-{name}-{marker}",
            email=f"udh-{name}-{marker}@t.test",
            full_name=name,
            password="x",
            is_superuser=super_admin,
            platform_role="SUPER_ADMIN" if super_admin else "NONE",
            auth_method="MARVIN",
            login_attemps=0,
        )
    )
    return uid


@pytest.fixture
def world(db_session):
    """A super admin, and a user who uploaded an asset, made a resource, an API client and a token, and caused a logged event."""
    from marvin.services.group.group_purge import purge_group_dependents

    marker = uuid.uuid4().hex[:8]
    group = Groups(session=db_session, name=f"udh-{marker}", slug=f"udh-{marker}")
    db_session.add(group)
    db_session.flush()
    admin = _user(db_session, group.id, "admin", marker, super_admin=True)
    author = _user(db_session, group.id, "author", marker)
    db_session.flush()
    gid = group.id
    made = SimpleNamespace(
        asset=Assets(
            session=db_session,
            group_id=gid,
            slug=f"a-{marker}",
            name="Asset",
            original_filename="a.jpg",
            filename="a.jpg",
            extension="jpg",
            file_size=1,
            mime_type="image/jpeg",
            asset_type="image",
            checksum="x",
            storage_provider="local",
            storage_key=f"key-{marker}",
            uploaded_by=author,
        ),
        resource=Resources(session=db_session, group_id=gid, slug=f"r-{marker}", name="Res", resource_type="tool", created_by=author),
        client=APIClients(
            session=db_session, group_id=gid, name="Client", slug=f"c-{marker}", token_hash=f"h-{marker}", permissions={}, created_by=author
        ),
        # a token the admin owns but the author made: deleting the author must not need it gone
        token=LongLiveToken(session=db_session, name="T", token_hash=f"t-{marker}", user_id=admin, created_by=author, enabled=True),
        event=EventLogModel(
            event_id=uuid.uuid4(),
            event_type="asset.uploaded",
            occurred_at=datetime.now(UTC),
            workspace_id=gid,
            user_id=author,
            integration_id="marvin",
            event_data={},
            message_title="Uploaded",
        ),
    )
    db_session.add_all(vars(made).values())
    db_session.commit()
    ids = SimpleNamespace(**{name: row.id for name, row in vars(made).items()})
    client = TestClient(app, headers={"Authorization": f"Bearer {create_access_token({'sub': str(admin)})}"})
    yield SimpleNamespace(client=client, author=author, ids=ids)
    db_session.rollback()
    purge_group_dependents(db_session, gid)
    for model, key in (
        (EventLogModel, ids.event),
        (LongLiveToken, ids.token),
        (APIClients, ids.client),
        (Resources, ids.resource),
        (Assets, ids.asset),
    ):
        db_session.query(model).filter(model.id == key).delete()
    db_session.query(Users).filter(Users.id.in_([admin, author])).delete()
    db_session.query(Groups).filter(Groups.id == gid).delete()
    db_session.commit()


def test_deleting_a_user_keeps_what_they_made_with_no_author(world, db_session):
    res = world.client.delete(f"/api/admin/users/{world.author}")

    assert res.status_code == 200, res.text
    db_session.expire_all()
    assert db_session.get(Users, world.author) is None
    ids = world.ids
    assert db_session.get(Assets, ids.asset).uploaded_by is None
    assert db_session.get(Resources, ids.resource).created_by is None
    assert db_session.get(APIClients, ids.client).created_by is None
    assert db_session.get(LongLiveToken, ids.token).created_by is None
    assert db_session.get(EventLogModel, ids.event).user_id is None


def test_the_listings_still_read_a_row_whose_author_is_gone(world, db_session):
    """The read schemas must take the null, or the asset and resource reads would fail after a delete."""
    from marvin.schemas.platform.assets import AssetRead
    from marvin.schemas.platform.resources import ResourceRead

    assert world.client.delete(f"/api/admin/users/{world.author}").status_code == 200
    db_session.expire_all()

    assert AssetRead.model_validate(db_session.get(Assets, world.ids.asset)).uploaded_by is None
    assert ResourceRead.model_validate(db_session.get(Resources, world.ids.resource)).created_by is None
