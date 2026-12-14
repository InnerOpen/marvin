"""The startup-info endpoints dump the app settings; neither may carry a credential.

`GET /api/app/about/startup-info` is open to any signed-in user (and any API token), and its admin
twin to super admins. Both returned `DEFAULT_PASSWORD` — the initial admin's password — in plain text,
and the user route also returned the `DB_PROVIDER` object, whose `POSTGRES_URL_OVERRIDE` is a plain
connection string that can embed the database password.
"""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from marvin.app import app
from marvin.core.config import get_app_settings
from marvin.core.dependencies import get_current_user
from marvin.db.models.users.roles import PlatformRole

ROUTES = {
    "any user": ("/api/app/about/startup-info", PlatformRole.NONE),
    "admin": ("/api/admin/about/startup-info", PlatformRole.SUPER_ADMIN),
}


@pytest.fixture
def sign_in():
    def _sign_in(platform_role):
        caller = SimpleNamespace(
            id=None, group_id=None, active_group_id=None, is_superuser=False, platform_role=platform_role, workspace_memberships=[]
        )
        app.dependency_overrides[get_current_user] = lambda: caller
        return TestClient(app)

    yield _sign_in
    app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.parametrize(("path", "platform_role"), ROUTES.values(), ids=ROUTES.keys())
def test_startup_info_carries_no_default_password_or_db_provider(sign_in, path, platform_role):
    password = get_app_settings().DEFAULT_PASSWORD
    assert password  # always set: generated at startup when the env doesn't provide one

    res = sign_in(platform_role).get(path)

    assert res.status_code == 200, res.text
    leaked = password in res.text  # not asserted directly, so a failure doesn't print the password
    assert not leaked
    assert res.json().get("defaultPassword") in (None, "*****")
    assert "dbProvider" not in res.json()


def test_the_startup_log_carries_no_database_url_password(monkeypatch):
    """The settings the server logs as it starts, on an install that configures Postgres by URL."""
    import asyncio
    import contextlib

    from marvin import app as app_module
    from marvin.core.settings.db_providers import PostgresProvider
    from marvin.db import init_db
    from marvin.services.mcp_remote.transport import transport

    lines: list[str] = []
    monkeypatch.setattr(app_module.logger, "info", lambda message, *args, **kwargs: lines.append(str(message)))
    monkeypatch.setattr(init_db, "main", lambda: None)

    @contextlib.asynccontextmanager
    async def no_mcp():
        yield

    monkeypatch.setattr(transport, "running", no_mcp)
    monkeypatch.setattr(app_module, "_start_interrupted_run_sweep", lambda started_at: None)
    monkeypatch.setattr(app_module.settings, "SCHEDULER_ENABLED", False)
    url = "postgresql://marvin:url-password-marker@db.internal:5432/marvin"
    monkeypatch.setattr(app_module.settings, "DB_PROVIDER", PostgresProvider(POSTGRES_URL_OVERRIDE=url))

    async def start_and_stop():
        async with app_module.lifespan_fn(app_module.app):
            pass

    asyncio.run(start_and_stop())

    assert any('"PRODUCTION"' in line for line in lines)  # the settings dump was logged
    leaked = any("url-password-marker" in line for line in lines)  # not asserted directly, so a failure doesn't print it
    assert not leaked


@pytest.mark.parametrize(("path", "platform_role"), ROUTES.values(), ids=ROUTES.keys())
def test_startup_info_carries_no_undeclared_env_file_key(sign_in, monkeypatch, path, platform_role):
    """A key `.env` holds that AppSettings doesn't declare (a plugin's API key, POSTGRES_PASSWORD) is absorbed as an
    extra field; nothing knows to mask it, so it is never served."""
    monkeypatch.setitem(get_app_settings().__pydantic_extra__, "some_plugin_api_key", "undeclared-marker")

    res = sign_in(platform_role).get(path)

    assert res.status_code == 200, res.text
    assert "undeclared-marker" not in res.text
