"""AI provider and MCP server addresses a workspace sets must be public in production, unless the operator allows them
(AI_ALLOWED_PRIVATE_HOSTS). Addresses the operator sets are not restricted. No test here looks a real name up."""

import logging
import socket
import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from marvin_integration_sdk.ai import BASE_URL, Credential

from marvin.core.config import get_app_settings
from marvin.db.models.groups.ai_providers import AIProviderModel
from marvin.db.models.groups.ai_settings import WorkspaceAISettingsModel
from marvin.db.models.groups.mcp_servers import WorkspaceMcpServerModel
from marvin.db.models.users.roles import WorkspaceRole
from marvin.routes.ai import operations_controller as oc
from marvin.services.ai import factory, mcp_client, registry
from marvin.services.ai.addresses import ALLOW_SETTING, AddressRefusedError, check_workspace_address
from tests.signed_in import team  # noqa: F401 — fixture

MCP = "/api/ai/mcp-servers"
PROVIDERS = "/api/ai/providers"

PUBLIC, PRIVATE = "93.184.216.34", "10.1.2.3"
HOSTS = {
    "public.example.test": [PUBLIC],
    "internal.example.test": [PRIVATE],
    "mixed.example.test": [PUBLIC, PRIVATE],
    "metadata.example.test": ["169.254.169.254"],
}
INTERNAL_URL = "http://internal.example.test:11434"
PUBLIC_URL = "https://public.example.test/v1"


@pytest.fixture(autouse=True)
def dns(monkeypatch):
    """The names above, and nothing else: any other ``.test`` name doesn't resolve. IP literals read as themselves."""
    real = socket.getaddrinfo

    def lookup(host, port, *args, **kwargs):
        name = host.decode() if isinstance(host, bytes) else host
        if name in HOSTS:
            return [info for address in HOSTS[name] for info in real(address, port, *args, **kwargs)]
        if name.endswith(".test"):
            raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")
        return real(host, port, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", lookup)


@pytest.fixture
def production(monkeypatch):
    monkeypatch.setattr(get_app_settings(), "PRODUCTION", True)
    monkeypatch.setattr(get_app_settings(), ALLOW_SETTING, "")


def _allow(monkeypatch, entries: str) -> None:
    monkeypatch.setattr(get_app_settings(), ALLOW_SETTING, entries)


# ── the rule ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:11434",
        "http://169.254.169.254/latest/meta-data",
        "http://10.0.0.5/v1",
        "http://[::1]:11434",
        "http://[::ffff:127.0.0.1]/",
        "http://[fd00::1]/",
        "http://0.0.0.0/",
        "http://2130706433/",
        "http://127.1/",
        INTERNAL_URL,
        "https://mixed.example.test",
        "https://metadata.example.test",
        "https://nowhere.example.test",
        "http://public.example.test@10.0.0.5/",
        "file:///etc/passwd",
        "ftp://public.example.test/",
        "public.example.test:11434",
        "http://",
        "not a url",
    ],
)
def test_an_address_that_is_not_public_is_refused_in_production(production, url):
    with pytest.raises(AddressRefusedError, match=ALLOW_SETTING):
        check_workspace_address(url)


@pytest.mark.parametrize("url", [PUBLIC_URL, f"http://{PUBLIC}:8080", "https://[2606:4700:4700::1111]/"])
def test_a_public_address_passes(production, url):
    check_workspace_address(url)


def test_the_message_names_the_host_and_never_the_credentials_or_what_it_resolved_to(production):
    with pytest.raises(AddressRefusedError) as refused:
        check_workspace_address("http://user:hunter2@internal.example.test/v1?key=sk-123")

    message = str(refused.value)
    assert "internal.example.test" in message
    assert all(secret not in message for secret in ("hunter2", "sk-123", PRIVATE))


def test_development_may_point_at_its_own_machine(monkeypatch):
    monkeypatch.setattr(get_app_settings(), "PRODUCTION", False)

    check_workspace_address("http://localhost:11434")


@pytest.mark.parametrize(
    "allowed, url",
    [
        ("internal.example.test", INTERNAL_URL),
        ("other, Internal.Example.Test. ", INTERNAL_URL),
        ("10.0.0.0/8", INTERNAL_URL),
        ("10.1.2.3", INTERNAL_URL),
        ("10.0.0.0/8", "https://mixed.example.test"),
        ("::1", "http://[::1]:11434"),
        ("[::1]", "http://[::1]:11434"),
        ("127.0.0.0/8,::1/128", "http://127.0.0.1:11434"),
    ],
)
def test_the_operator_can_allow_a_named_host_or_network(production, monkeypatch, allowed, url):
    _allow(monkeypatch, allowed)

    check_workspace_address(url)


@pytest.mark.parametrize(
    "allowed, url",
    [
        ("internal.example.test", "http://10.9.9.9/"),
        ("internal.example.test", "https://metadata.example.test"),
        ("example.test", INTERNAL_URL),
        ("10.0.0.0/8", "https://metadata.example.test"),
        ("192.168.0.0/16, not/a-network", INTERNAL_URL),
    ],
)
def test_allowing_one_address_allows_no_other(production, monkeypatch, allowed, url):
    _allow(monkeypatch, allowed)

    with pytest.raises(AddressRefusedError):
        check_workspace_address(url)


# ── AI providers ──────────────────────────────────────────────────────


class _Provider:
    """Stands in for the provider plugins, which are not installed for tests; records what was built."""

    provider_type = "ollama"
    credentials = (BASE_URL, Credential("gateway", "Gateway"))
    built: list[str | None] = []

    def __init__(self, base_url=None):
        self.base_url = base_url
        self.built.append(base_url)

    @classmethod
    def from_credentials(cls, values):
        return cls(base_url=values.get("base_url"))

    def list_models(self):
        return ["llama3:8b"]

    def test_connection(self):
        return True, "Connected"

    def pull_model(self, name, on_progress):
        pass


@pytest.fixture
def provider_class(monkeypatch) -> type[_Provider]:
    fake = type("FakeProvider", (_Provider,), {"built": []})
    monkeypatch.setattr(registry, "provider_class", lambda slug: fake)
    return fake


@pytest.fixture
def admin(team):  # noqa: F811
    return team.client(WorkspaceRole.ADMIN)


def _stored_provider(db_session, group_id, base_url, **extra) -> AIProviderModel:
    """A row written before the rule (or in development): saved without the routes' check."""
    values = {"name": "Local", "slug": "local", "provider_type": "ollama", "base_url": base_url, "enabled": True, "is_default": True, **extra}
    row = AIProviderModel(session=db_session, group_id=group_id, **values)
    db_session.add(row)
    db_session.commit()
    db_session.refresh(row)
    return row


def _new_provider(client, base_url, **extra):
    return client.post(PROVIDERS, json={"name": "Local", "slug": "local", "providerType": "ollama", "baseUrl": base_url, **extra})


@pytest.mark.parametrize("extra", [{"baseUrl": INTERNAL_URL}, {"baseUrl": None, "metadataJson": {"gateway": INTERNAL_URL}}])
def test_saving_a_provider_with_an_internal_address_is_refused(production, admin, provider_class, extra):
    refused = _new_provider(admin, None, **extra)

    assert refused.status_code == 422, refused.text
    assert ALLOW_SETTING in refused.json()["detail"]
    assert admin.get(PROVIDERS).json() == []


@pytest.mark.parametrize("base_url", [PUBLIC_URL, None, ""])
def test_saving_a_provider_with_a_public_or_no_address_works(production, admin, provider_class, base_url):
    assert _new_provider(admin, base_url).status_code == 201


def test_changing_a_provider_to_an_internal_address_is_refused(production, admin, provider_class):
    provider_id = _new_provider(admin, PUBLIC_URL).json()["id"]
    url = f"{PROVIDERS}/{provider_id}"

    refused = admin.patch(url, json={"baseUrl": INTERNAL_URL})

    assert refused.status_code == 422, refused.text
    assert admin.get(url).json()["baseUrl"] == PUBLIC_URL


def test_a_stored_internal_provider_can_still_be_read_renamed_and_switched_off(production, admin, team, db_session, provider_class):  # noqa: F811
    url = f"{PROVIDERS}/{_stored_provider(db_session, team.gid, INTERNAL_URL).id}"

    assert admin.get(url).json()["baseUrl"] == INTERNAL_URL
    assert admin.patch(url, json={"name": "Renamed"}).status_code == 200
    assert admin.patch(url, json={"enabled": False, "baseUrl": INTERNAL_URL}).status_code == 200
    assert admin.patch(url, json={"enabled": True}).status_code == 422


def test_testing_a_stored_internal_provider_says_why_and_connects_nowhere(production, admin, team, db_session, provider_class):  # noqa: F811
    row = _stored_provider(db_session, team.gid, INTERNAL_URL)

    result = admin.post(f"{PROVIDERS}/{row.id}/test").json()

    assert result["success"] is False
    assert ALLOW_SETTING in result["message"]
    assert provider_class.built == []


def _ai_on(db_session, group_id, **settings) -> None:
    db_session.add(WorkspaceAISettingsModel(session=db_session, group_id=group_id, enabled=True, **settings))
    db_session.commit()


def test_using_a_stored_internal_provider_is_refused(production, team, db_session, provider_class):  # noqa: F811
    _ai_on(db_session, team.gid, credential_mode="workspace")
    _stored_provider(db_session, team.gid, INTERNAL_URL)

    with pytest.raises(AddressRefusedError, match=ALLOW_SETTING):
        factory.get_workspace_ai_provider(db_session, team.gid)

    assert provider_class.built == []


def test_a_name_that_later_resolves_inside_is_refused_at_use(production, monkeypatch, team, db_session, provider_class):  # noqa: F811
    _ai_on(db_session, team.gid, credential_mode="workspace")
    _stored_provider(db_session, team.gid, PUBLIC_URL)
    factory.get_workspace_ai_provider(db_session, team.gid)

    monkeypatch.setitem(HOSTS, "public.example.test", [PRIVATE])

    with pytest.raises(AddressRefusedError):
        factory.get_workspace_ai_provider(db_session, team.gid)


def test_the_operators_own_address_is_not_restricted(production, monkeypatch, team, db_session, provider_class):  # noqa: F811
    _ai_on(db_session, team.gid, credential_mode="platform", provider="ollama")
    monkeypatch.setattr(get_app_settings(), "OLLAMA_BASE_URL", INTERNAL_URL)

    assert factory.get_workspace_ai_provider(db_session, team.gid).base_url == INTERNAL_URL


@pytest.mark.parametrize("method, path, body", [("GET", "/api/ai/installed-models", None), ("POST", "/api/ai/models/pull", {"name": "qwen"})])
def test_ollama_models_are_not_listed_or_pulled_from_an_internal_workspace_address(
    production,
    admin,
    team,  # noqa: F811
    db_session,
    provider_class,
    method,
    path,
    body,
):
    _stored_provider(db_session, team.gid, INTERNAL_URL)

    refused = admin.request(method, path, json=body)

    assert refused.status_code == 422, refused.text
    assert ALLOW_SETTING in refused.json()["detail"]
    assert provider_class.built == []


def test_ollama_models_are_listed_from_the_operators_internal_address(production, monkeypatch, admin, provider_class):
    monkeypatch.setattr(get_app_settings(), "OLLAMA_BASE_URL", INTERNAL_URL)

    assert admin.get("/api/ai/installed-models").status_code == 200
    assert provider_class.built == [INTERNAL_URL]


def test_an_operation_that_can_do_without_ai_still_reports_a_refused_address(monkeypatch):
    def refuse(session, group_id):
        raise AddressRefusedError("refused: see the setting")

    monkeypatch.setattr(factory, "get_workspace_ai_provider", refuse)
    for name, value in (("session", None), ("group_id", uuid.uuid4()), ("logger", logging.getLogger("test"))):
        monkeypatch.setattr(oc.AIOperationsController, name, property(lambda self, v=value: v), raising=False)

    with pytest.raises(HTTPException) as failed:
        object.__new__(oc.AIOperationsController)._configured_provider()

    assert failed.value.status_code == 503
    assert "refused: see the setting" in failed.value.detail


def test_reindexing_reports_a_refused_address(production, admin, team, db_session, provider_class):  # noqa: F811
    _ai_on(db_session, team.gid, credential_mode="workspace")
    _stored_provider(db_session, team.gid, INTERNAL_URL)

    refused = admin.post("/api/ai/embeddings/reindex", json={"scope": "workspace"})

    assert refused.status_code == 503, refused.text
    assert ALLOW_SETTING in refused.json()["detail"]


def test_a_tool_that_needs_the_provider_says_why_it_has_none(production, admin, team, db_session, provider_class):  # noqa: F811
    _ai_on(db_session, team.gid, credential_mode="workspace")
    _stored_provider(db_session, team.gid, INTERNAL_URL)

    result = admin.post("/api/ai/tools/run_agent/invoke", json={"args": {"agent": "ask", "message": "hello"}}).json()

    assert ALLOW_SETTING in result["error"]


# ── MCP servers ───────────────────────────────────────────────────────


@pytest.fixture
def mcp_calls(monkeypatch) -> list[str]:
    """Every address the MCP client would have connected to."""
    calls: list[str] = []
    monkeypatch.setattr(mcp_client, "list_tools", lambda url, *args: calls.append(url) or [])
    monkeypatch.setattr(mcp_client, "call_tool", lambda url, *args, **kwargs: calls.append(url) or ("ok", False))
    return calls


def _stored_server(db_session, group_id, url) -> WorkspaceMcpServerModel:
    row = WorkspaceMcpServerModel(session=db_session, group_id=group_id, name="Brain", slug="brain", transport="http", url=url, enabled=True)
    db_session.add(row)
    db_session.commit()
    db_session.refresh(row)
    return row


def test_registering_or_moving_an_mcp_server_to_an_internal_address_is_refused(production, admin):
    refused = admin.post(MCP, json={"name": "Brain", "url": INTERNAL_URL})
    assert refused.status_code == 422, refused.text
    assert ALLOW_SETTING in refused.json()["detail"]

    created = admin.post(MCP, json={"name": "Brain", "url": PUBLIC_URL})
    assert created.status_code == 201, created.text
    url = f"{MCP}/{created.json()['id']}"
    assert admin.patch(url, json={"url": INTERNAL_URL}).status_code == 422
    assert admin.get(url).json()["url"] == PUBLIC_URL


def test_a_stored_internal_mcp_server_says_why_and_is_not_contacted(production, admin, team, db_session, mcp_calls):  # noqa: F811
    row = _stored_server(db_session, team.gid, INTERNAL_URL)

    result = admin.post(f"{MCP}/{row.id}/test").json()
    assert result["success"] is False
    assert ALLOW_SETTING in result["message"]
    with pytest.raises(mcp_client.McpClientError, match=ALLOW_SETTING):
        mcp_client.call_server_tool(row, "search")

    assert mcp_calls == []
    assert admin.patch(f"{MCP}/{row.id}", json={"enabled": False}).status_code == 200


def test_an_allowed_mcp_server_is_contacted(production, monkeypatch, mcp_calls):
    _allow(monkeypatch, "internal.example.test")
    server = SimpleNamespace(url=INTERNAL_URL, transport="http", secret_ref=None, group_id=None)

    mcp_client.list_server_tools(server)
    mcp_client.call_server_tool(server, "search")

    assert mcp_calls == [INTERNAL_URL, INTERNAL_URL]
