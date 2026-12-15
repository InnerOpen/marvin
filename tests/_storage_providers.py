"""Fixtures and helpers that several test modules share, first written for ``test_storage_providers``."""

import importlib.metadata
from types import SimpleNamespace

import pytest
from marvin_integration_sdk.storage import Setting, StoragePlugin
from marvin_integration_sdk.storage.memory import MemoryStorageProvider

from marvin.core.config import get_app_settings
from marvin.services.storage import provider_factory, registry

# --------------------------------------------------------------------------------------------------
# Registry
# --------------------------------------------------------------------------------------------------


class FakeRemote(MemoryStorageProvider):
    """A stand-in cloud provider: one shared object store, URLs on a CDN host."""

    slug = "fakes3"
    settings = (Setting("FAKES3_PUBLIC_URL", default="https://cdn.example.test"),)
    store: dict = {}

    @classmethod
    def from_config(cls, config):
        provider = cls(config["FAKES3_PUBLIC_URL"])
        provider.objects = cls.store
        return provider


class _EP:
    def __init__(self, name, exported, dist="marvin-storage-fake", version="0.1.0"):
        self.name, self._exported = name, exported
        self.dist = SimpleNamespace(name=dist, version=version)

    def load(self):
        if isinstance(self._exported, Exception):
            raise self._exported
        return self._exported


@pytest.fixture
def entry_points(monkeypatch):
    """Install stand-in `marvin.storage_providers` entry points; the registry reloads around the test."""
    real = importlib.metadata.entry_points
    installed: list[_EP] = []

    def fake(group=None, **kw):
        return list(installed) if group == "marvin.storage_providers" else real(group=group, **kw)

    monkeypatch.setattr(importlib.metadata, "entry_points", fake)
    registry.reset()
    provider_factory.reset_provider_cache()
    FakeRemote.store = {}
    yield installed
    registry.reset()
    provider_factory.reset_provider_cache()


FAKE_PLUGIN = StoragePlugin(slug="fakes3", name="Fake S3", provider=FakeRemote)


def _settings(**update):
    return get_app_settings().model_copy(update=update)
