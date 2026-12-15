"""Fixtures and helpers that several test modules share, first written for ``test_opaque_storage_keys``."""

import io
import uuid
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from fastapi import UploadFile
from fastapi.testclient import TestClient
from marvin_integration_sdk.storage import Setting, StoragePlugin
from marvin_integration_sdk.storage.memory import MemoryStorageProvider

from marvin.db.models.users.roles import PlatformRole
from marvin.services.storage import provider_factory
from marvin.services.storage.local_provider import LocalStorageProvider
from tests._storage_providers import _EP, _settings, entry_points  # noqa: F401


class DomainRemote(MemoryStorageProvider):
    """A stand-in cloud provider that builds its URLs from STORAGE_REMOTE_PUBLIC_URL (as the s3 plugin does)."""

    slug = "cloud"
    settings = (Setting("STORAGE_REMOTE_PUBLIC_URL", default="https://cdn.default.test"),)
    store: dict = {}

    @classmethod
    def from_config(cls, config):
        provider = cls(config["STORAGE_REMOTE_PUBLIC_URL"])
        provider.objects = cls.store
        return provider


CLOUD = StoragePlugin(slug="cloud", name="Cloud", provider=DomainRemote)


@pytest.fixture
def platform(entry_points, monkeypatch, tmp_path):  # noqa: F811
    from marvin.db.db_setup import session_context
    from marvin.db.models.platform.platform_settings import PlatformSettingsModel

    entry_points.append(_EP("cloud", CLOUD))
    DomainRemote.store = {}
    settings = _settings(
        STORAGE_PROVIDER="local", STORAGE_LOCAL_ROOT=tmp_path / "local", STORAGE_LOCAL_PUBLIC_BASE_URL="https://api.example.test/assets"
    )
    monkeypatch.setattr(provider_factory, "_settings", lambda: settings)

    def clear():
        with session_context() as session:
            session.query(PlatformSettingsModel).filter(PlatformSettingsModel.key == provider_factory.UPLOAD_SETTING_KEY).delete()
            session.commit()
        provider_factory.reset_provider_cache()

    clear()
    yield SimpleNamespace(local=LocalStorageProvider(root=tmp_path / "local"), root=tmp_path / "local")
    clear()


def _make_workspace(db_session, label):
    from marvin.db.models.groups import Groups
    from marvin.db.models.users import Users

    gid, uid = uuid.uuid4(), uuid.uuid4()
    marker = gid.hex[:8]
    g = Groups(session=db_session, name=f"{label} {marker}", slug=f"{label.lower()}-{marker}")
    g.id = gid
    db_session.add(g)
    db_session.flush()
    db_session.execute(
        sa.insert(Users.__table__).values(
            id=uid,
            group_id=gid,
            full_name="Ada Admin",
            username=f"ok-{marker}",
            email=f"ok-{marker}@x.test",
            auth_method="MARVIN",
            is_superuser=False,
            platform_role="SUPER_ADMIN",
            admin=True,
        )
    )
    db_session.commit()
    return SimpleNamespace(gid=gid, uid=uid, slug=f"{label.lower()}-{marker}", name=f"{label} {marker}")


def _drop_workspace(db_session, w):
    from marvin.db.models.groups import Groups
    from marvin.db.models.platform import Assets, StorageKeyAliasModel
    from marvin.db.models.platform.event_log import EventLogModel
    from marvin.db.models.users import Users

    db_session.rollback()
    ids = [a for (a,) in db_session.query(Assets.id).filter(Assets.group_id == w.gid)]
    if ids:
        db_session.query(StorageKeyAliasModel).filter(StorageKeyAliasModel.asset_id.in_(ids)).delete()
    # a platform event (a storage setting changed) has no workspace: it is the admin's
    db_session.query(EventLogModel).filter(sa.or_(EventLogModel.workspace_id == w.gid, EventLogModel.user_id == w.uid)).delete()
    db_session.query(Assets).filter(Assets.group_id == w.gid).delete()
    db_session.query(Users).filter(Users.group_id == w.gid).delete()
    db_session.query(Groups).filter(Groups.id == w.gid).delete()
    db_session.commit()


@pytest.fixture
def workspace(db_session, platform):
    w = _make_workspace(db_session, "Opaque")
    yield w
    _drop_workspace(db_session, w)


@pytest.fixture
def other_workspace(db_session, platform):
    w = _make_workspace(db_session, "Other")
    yield w
    _drop_workspace(db_session, w)


def _service(db_session, workspace):
    from marvin.repos.all_repositories import get_repositories
    from marvin.services.assets.asset_storage_service import AssetStorageService

    return AssetStorageService(get_repositories(db_session, group_id=workspace.gid), provider_factory.get_storage_provider())


def _upload(db_session, workspace, name="photo.txt", data=b"hello"):
    from marvin.schemas.platform.assets import AssetUploadRequest

    slug = f"up-{uuid.uuid4().hex[:8]}"
    return _service(db_session, workspace).upload_asset(
        UploadFile(file=io.BytesIO(data), filename=name), AssetUploadRequest(slug=slug, name=name), workspace.gid, workspace.uid
    )


@pytest.fixture
def member(workspace):
    from marvin.app import app
    from marvin.core.dependencies import get_current_user
    from marvin.db.models.users.roles import WorkspaceRole

    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=workspace.uid,
        group_id=workspace.gid,
        active_group_id=workspace.gid,
        admin=True,
        is_superuser=False,
        full_name="Ada Admin",
        username="ada",
        email="a@x.test",
        platform_role=PlatformRole.SUPER_ADMIN,
        workspace_memberships=[SimpleNamespace(group_id=workspace.gid, workspace_role=WorkspaceRole.ADMIN)],
        get_workspace_role=lambda group_id: WorkspaceRole.ADMIN,
    )
    yield TestClient(app)
    app.dependency_overrides.pop(get_current_user, None)
