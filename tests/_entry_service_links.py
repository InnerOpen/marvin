"""Fixtures and helpers that several test modules share, first written for ``test_entry_service_links``."""

import uuid

from pytest import fixture

from marvin.db.models.platform import Assets, AssetTags, Entries, EntryAssets, EntryTags, EntryTypes, Tags


@fixture
def workspace(db_session):
    """A throwaway workspace with an entry + one asset (created via core inserts for the FK-heavy rows)."""
    from marvin.db.models.groups import Groups
    from marvin.db.models.users.users import Users

    gid = uuid.uuid4()
    marker = gid.hex[:8]
    g = Groups(session=db_session, name=f"lnk-{marker}", slug=f"lnk-{marker}")
    g.id = gid
    db_session.add(g)
    db_session.flush()

    uid = uuid.uuid4()
    db_session.execute(
        Users.__table__.insert().values(
            id=uid,
            group_id=gid,
            username=f"u-{marker}",
            email=f"u-{marker}@t.test",
            full_name="U",
            is_superuser=False,
            platform_role="NONE",
            auth_method="MARVIN",
        )
    )

    et = EntryTypes(session=db_session, group_id=gid, name="Note", slug="note", schema_json={})
    et.id = uuid.uuid4()
    db_session.add(et)
    db_session.flush()

    entry = Entries(session=db_session, group_id=gid, entry_type_id=et.id, title="T", slug=f"t-{marker}")
    db_session.add(entry)

    aid = uuid.uuid4()
    db_session.execute(
        Assets.__table__.insert().values(
            id=aid,
            group_id=gid,
            slug="hero-img",
            name="Hero Image",
            original_filename="hero.jpg",
            filename="hero",
            extension="jpg",
            file_size=1234,
            mime_type="image/jpeg",
            asset_type="image",
            checksum="abc",
            storage_provider="local",
            storage_key=f"k/{marker}.jpg",
            uploaded_by=uid,
        )
    )
    db_session.commit()

    yield gid, entry.id, aid

    db_session.query(EntryTags).delete()
    db_session.query(AssetTags).delete()
    db_session.query(EntryAssets).delete()
    db_session.query(Tags).filter(Tags.group_id == gid).delete()
    db_session.query(Entries).filter(Entries.group_id == gid).delete()
    db_session.execute(Assets.__table__.delete().where(Assets.group_id == gid))
    db_session.query(EntryTypes).filter(EntryTypes.group_id == gid).delete()
    db_session.execute(Users.__table__.delete().where(Users.group_id == gid))
    db_session.query(Groups).filter(Groups.id == gid).delete()
    db_session.commit()
