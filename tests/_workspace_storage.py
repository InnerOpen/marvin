"""Fixtures and helpers that several test modules share, first written for ``test_workspace_storage``."""

import io
import uuid
from types import SimpleNamespace

import pytest
from fastapi import UploadFile
from marvin_integration_sdk.storage import Setting, StoragePlugin
from marvin_integration_sdk.storage.memory import MemoryBackupTarget, MemoryStorageProvider

from marvin.services.storage import workspace as ws_storage
from tests._opaque_storage_keys import _drop_workspace, _make_workspace, platform  # noqa: F401
from tests._storage_providers import _EP, entry_points  # noqa: F401

R2 = "https://acct.r2.cloudflarestorage.com"


class BucketProvider(MemoryStorageProvider):
    """A bucket per name, shared across instances, so a rebuilt provider sees the same files."""

    slug = "bucket"
    buckets: dict = {}
    settings = (Setting("B_BUCKET", required=True), Setting("B_ENDPOINT"), Setting("B_KEY_ID"), Setting("B_KEY", secret=True), Setting("B_PUBLIC"))
    workspace_settings = (
        Setting("B_BUCKET", required=True),
        Setting("B_ENDPOINT"),
        Setting("B_KEY_ID", required=True),  # like S3's access key ID: required, not secret
        Setting("B_KEY", secret=True, required=True),
        Setting("B_PUBLIC", required=True),
    )
    endpoint_setting = "B_ENDPOINT"
    public_url_setting = "B_PUBLIC"

    @classmethod
    def from_config(cls, config):
        provider = cls.buckets.setdefault(config["B_BUCKET"], cls(public_base_url=config["B_PUBLIC"]))
        provider.key_used = (config["B_KEY_ID"], config["B_KEY"])
        return provider


class BucketTarget(MemoryBackupTarget):
    """The stand-in plugin's backup target: a bucket per name, shared across instances."""

    slug = "bucket"
    buckets: dict = {}
    settings = (Setting("T_BUCKET", required=True), Setting("T_ENDPOINT"), Setting("T_KEY", secret=True))
    workspace_settings = (Setting("T_BUCKET", required=True), Setting("T_ENDPOINT"), Setting("T_KEY", secret=True, required=True))
    endpoint_setting = "T_ENDPOINT"

    @classmethod
    def from_config(cls, config):
        return cls.buckets.setdefault(config["T_BUCKET"], cls())


@pytest.fixture
def byo(entry_points, platform, db_session, monkeypatch):  # noqa: F811
    """A workspace, the stand-in plugin installed, its key as a workspace secret, the policy on."""
    from marvin.db.models.groups.storage_settings import WorkspaceStorageConnectionModel, WorkspaceStorageSettingsModel
    from marvin.services.platform_settings import PlatformSettingsService
    from marvin.services.secrets import resolver

    entry_points.append(_EP("bucket", StoragePlugin(slug="bucket", name="Bucket", provider=BucketProvider, target=BucketTarget)))
    BucketProvider.buckets, BucketTarget.buckets = {}, {}
    secrets = {"their-key": "k-123", "their-key-id": "id-9"}
    monkeypatch.setattr(resolver, "resolve_secret", lambda slug, group_id=None: secrets.get(slug))
    PlatformSettingsService(db_session).set(ws_storage.POLICY_KEY, {"allowed": True, "allowed_plugins": ["bucket"]})
    ws_storage.reset_cache()
    w = _make_workspace(db_session, "Byo")
    yield SimpleNamespace(workspace=w, secrets=secrets)
    db_session.rollback()
    db_session.query(WorkspaceStorageSettingsModel).filter_by(group_id=w.gid).delete()
    db_session.query(WorkspaceStorageConnectionModel).filter_by(group_id=w.gid).delete()
    PlatformSettingsService(db_session).set(ws_storage.POLICY_KEY, {})
    db_session.commit()
    _drop_workspace(db_session, w)
    ws_storage.reset_cache()


def _upload(db_session, gid, uid, data=b"theirs"):
    from marvin.repos.all_repositories import get_repositories
    from marvin.schemas.platform.assets import AssetUploadRequest
    from marvin.services.assets.asset_storage_service import AssetStorageService

    service = AssetStorageService.for_workspace(get_repositories(db_session, group_id=gid))
    slug = f"byo-{uuid.uuid4().hex[:8]}"
    return service.upload_asset(UploadFile(file=io.BytesIO(data), filename="note.txt"), AssetUploadRequest(slug=slug, name="note"), gid, uid)
