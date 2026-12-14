"""A secret store that can't be read says so; it never passes for an empty one."""

import sys
import types
import uuid

import pytest

from marvin.core.config import get_app_settings
from marvin.services.secrets.backends import bitwarden, disk, vault


@pytest.fixture
def disk_store(monkeypatch, tmp_path):
    monkeypatch.setattr(get_app_settings(), "SECRETS_DIR", str(tmp_path))
    return disk.DiskSecretBackend(), tmp_path


def test_disk_round_trips_and_leaves_no_temporary_file(disk_store):
    store, path = disk_store
    gid = uuid.uuid4()
    store.set("A", "one", gid)
    store.set("B", "two", gid)
    store.delete("A", gid)

    assert store.get("B", gid) == "two"
    assert store.list_slugs(gid) == ["B"]
    assert [f.name for f in path.iterdir()] == [f"{gid}.enc"]


@pytest.mark.parametrize("write", [lambda store, gid: store.set("NEW", "x", gid), lambda store, gid: store.delete("OLD", gid)])
def test_disk_never_overwrites_a_file_it_cannot_read(disk_store, write):
    store, path = disk_store
    gid = uuid.uuid4()
    unreadable = path / f"{gid}.enc"
    unreadable.write_bytes(b"not a secrets file")

    with pytest.raises(RuntimeError):
        write(store, gid)

    assert unreadable.read_bytes() == b"not a secrets file"


class InvalidPath(Exception):
    pass


@pytest.fixture
def vault_store(monkeypatch):
    """The Vault backend over a fake client that raises `state.error`."""
    state = types.SimpleNamespace(error=None)

    def fail(**kwargs):
        raise state.error

    client = types.SimpleNamespace(
        secrets=types.SimpleNamespace(kv=types.SimpleNamespace(v2=types.SimpleNamespace(read_secret_version=fail, list_secrets=fail)))
    )
    exceptions = types.ModuleType("hvac.exceptions")
    exceptions.InvalidPath = InvalidPath
    monkeypatch.setitem(sys.modules, "hvac", types.ModuleType("hvac"))
    monkeypatch.setitem(sys.modules, "hvac.exceptions", exceptions)
    monkeypatch.setattr(vault, "_get_client", lambda: client)
    return vault.VaultSecretBackend(), state


def test_vault_answers_none_only_for_a_secret_that_is_not_there(vault_store):
    store, state = vault_store
    state.error = InvalidPath()
    assert store.get("A") is None
    assert store.list_slugs() == []

    state.error = PermissionError("token expired")
    with pytest.raises(PermissionError):
        store.get("A")
    with pytest.raises(PermissionError):
        store.list_slugs()


def test_bitwarden_failures_are_not_a_missing_secret(monkeypatch):
    def unreachable():
        raise ConnectionError("unreachable")

    monkeypatch.setattr(bitwarden, "_get_client", unreachable)
    store = bitwarden.BitwardenSecretBackend()

    with pytest.raises(ConnectionError):
        store.get("A")
    with pytest.raises(ConnectionError):
        store.list_slugs()
