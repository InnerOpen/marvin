"""A secret store that can't be read says so; it never passes for an empty one."""

import sys
import types
import uuid

import pytest

from marvin.core.config import get_app_settings
from marvin.services.secrets.backends import bitwarden, disk, vault
from tests.signed_in import team  # noqa: F401 — fixture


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


def test_the_backend_name_is_read_in_one_spelling_and_a_typo_is_refused():
    from pydantic import ValidationError

    from marvin.core.settings.settings import AppSettings

    assert AppSettings.known_secret_backend(" Database ") == "database"
    assert AppSettings.known_secret_backend("") == "database"
    with pytest.raises(ValueError):
        AppSettings.known_secret_backend("valut")
    with pytest.raises(ValidationError, match="SECRET_BACKEND"):
        AppSettings(SECRET_BACKEND="valut")


def test_the_secrets_api_stores_through_the_configured_backend(monkeypatch, tmp_path, db_session, team):  # noqa: F811
    from marvin.db.models.groups.secrets import WorkspaceSecret
    from marvin.db.models.users.roles import WorkspaceRole
    from marvin.services.secrets import factory

    store = disk.DiskSecretBackend()
    monkeypatch.setattr(get_app_settings(), "SECRETS_DIR", str(tmp_path))
    monkeypatch.setattr(factory, "get_app_settings", lambda: types.SimpleNamespace(SECRET_BACKEND="disk"))
    factory.get_secret_backend.cache_clear()
    try:
        client = team.client(WorkspaceRole.ADMIN)
        made = client.post("/api/groups/secrets", json={"name": "Key", "slug": "API_KEY", "value": "v1"})
        assert made.status_code == 201, made.text
        secret = f"/api/groups/secrets/{made.json()['id']}"
        assert client.patch(secret, json={"value": "v2"}).status_code == 200
        assert store.get("API_KEY", team.gid) == "v2"
        assert client.delete(secret).status_code == 204
        assert store.get("API_KEY", team.gid) is None
    finally:
        factory.get_secret_backend.cache_clear()
        db_session.query(WorkspaceSecret).filter(WorkspaceSecret.group_id == team.gid).delete()
        db_session.commit()
