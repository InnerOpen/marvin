"""The workspace's AI configuration over HTTP: external MCP servers, AI providers and their models, and the Ollama
model list/pull. Providers and the MCP connection are fakes; nothing leaves the process.
"""

import time
import uuid
from types import SimpleNamespace

import pytest

from marvin.db.models.groups.mcp_servers import WorkspaceMcpServerModel
from marvin.db.models.users.roles import WorkspaceRole
from marvin.services.ai import factory, mcp_client, registry
from tests.signed_in import team  # noqa: F401 — fixture

MCP = "/api/ai/mcp-servers"
PROVIDERS = "/api/ai/providers"


@pytest.fixture
def admin(team):  # noqa: F811
    return team.client(WorkspaceRole.ADMIN)


def _refused_for_editor(team, calls: list[tuple[str, str, dict | None]]) -> list[tuple[str, str, int]]:  # noqa: F811
    """The calls an EDITOR was not refused with 403 (empty when all were)."""
    client = team.client(WorkspaceRole.EDITOR)
    results = [(method, url, client.request(method, url, json=body).status_code) for method, url, body in calls]
    return [result for result in results if result[2] != 403]


# ── MCP servers ───────────────────────────────────────────────────────


def _new_server(client, **extra):
    return client.post(MCP, json={"name": "Docs Search", "url": "https://mcp.example.com/sse", **extra})


def test_an_mcp_server_can_be_registered_read_changed_and_removed(admin):
    created = _new_server(admin)
    assert created.status_code == 201, created.text
    server = created.json()
    assert (server["slug"], server["enabled"]) == ("docs-search", False)

    url = f"{MCP}/{server['id']}"
    assert [s["id"] for s in admin.get(MCP).json()] == [server["id"]]
    assert admin.get(url).json()["name"] == "Docs Search"
    patched = admin.patch(url, json={"enabled": True, "allowedTools": ["search"]})
    assert patched.status_code == 200 and patched.json()["allowedTools"] == ["search"]
    assert admin.delete(url).status_code == 204
    assert admin.get(url).status_code == 404


@pytest.mark.parametrize("extra, expected", [({}, 409), ({"slug": "other", "transport": "stdio"}, 422)], ids=["same-slug", "stdio"])
def test_a_bad_mcp_registration_is_refused(admin, extra, expected):
    assert _new_server(admin).status_code == 201

    assert _new_server(admin, **extra).status_code == expected
    assert len(admin.get(MCP).json()) == 1


@pytest.mark.parametrize("works", [True, False], ids=["reachable", "unreachable"])
def test_testing_an_mcp_server_reports_its_tools_or_the_error(monkeypatch, admin, works):
    def list_tools(server, timeout=0):
        if not works:
            raise ConnectionError("no route to host")
        return [SimpleNamespace(name="search", description="Find", input_schema={}, read_only=True, destructive=False)]

    monkeypatch.setattr(mcp_client, "list_server_tools", list_tools)
    server_id = _new_server(admin).json()["id"]

    result = admin.post(f"{MCP}/{server_id}/test").json()

    assert result["success"] is works
    assert [t["name"] for t in result["tools"]] == (["search"] if works else [])
    assert works or "no route to host" in result["message"]


def test_managing_mcp_servers_needs_admin(team, admin):  # noqa: F811
    url = f"{MCP}/{_new_server(admin).json()['id']}"
    calls = [
        ("GET", MCP, None),
        ("POST", MCP, {"name": "x", "url": "https://x.example.com"}),
        ("GET", url, None),
        ("PATCH", url, {"enabled": True}),
        ("DELETE", url, None),
        ("POST", f"{url}/test", None),
    ]

    assert _refused_for_editor(team, calls) == []


def test_another_workspaces_mcp_server_is_not_found(db_session, admin):
    from marvin.db.models.groups import Groups

    other = Groups(session=db_session, name=f"o-{uuid.uuid4().hex[:8]}", slug=f"o-{uuid.uuid4().hex[:8]}")
    db_session.add(other)
    db_session.flush()
    row = WorkspaceMcpServerModel(session=db_session, group_id=other.id, name="Theirs", slug="theirs", url="https://t.example.com")
    db_session.add(row)
    db_session.commit()
    url = f"{MCP}/{row.id}"

    try:
        codes = [admin.get(url).status_code, admin.patch(url, json={"enabled": True}).status_code, admin.delete(url).status_code]
        assert codes == [404, 404, 404]
    finally:
        db_session.delete(row)
        db_session.delete(other)
        db_session.commit()


# ── Providers and their models ────────────────────────────────────────


class _Ollama:
    """A provider class: constructed by the models route, returned by the factory for the test route."""

    provider_type = "ollama"
    error: Exception | None = None
    pulled: list[str] = []

    def __init__(self, base_url=None):
        self.base_url = base_url

    def list_models(self):
        if self.error:
            raise self.error
        return ["llama3:8b"]

    def test_connection(self):
        return (False, str(self.error)) if self.error else (True, "Connected")

    def pull_model(self, name, on_progress):
        on_progress({"status": "downloading", "completed": 1, "total": 2})
        self.pulled.append(name)


@pytest.fixture
def ollama(monkeypatch) -> type[_Ollama]:
    """Stand in for the provider plugins, which are not installed for tests."""
    fake = type("FakeOllama", (_Ollama,), {"pulled": []})
    monkeypatch.setattr(registry, "provider_class", lambda slug: fake)
    monkeypatch.setattr(factory, "get_ai_provider", lambda *args: fake())
    return fake


def _new_provider(client, slug="local", **extra):
    body = {"name": slug.title(), "slug": slug, "providerType": "ollama", "baseUrl": "https://ollama.example.com", **extra}
    return client.post(PROVIDERS, json=body)


def test_a_provider_can_be_read_changed_and_removed(admin, ollama):
    provider_id = _new_provider(admin).json()["id"]
    url = f"{PROVIDERS}/{provider_id}"

    assert [p["id"] for p in admin.get(PROVIDERS).json()] == [provider_id]
    assert admin.get(url).json()["slug"] == "local"
    assert admin.patch(url, json={"name": "Workshop box"}).json()["name"] == "Workshop box"
    assert admin.delete(url).status_code == 204
    assert admin.get(url).status_code == 404


def test_only_one_provider_is_the_default(admin, ollama):
    first = _new_provider(admin, "first", isDefault=True).json()["id"]
    second = _new_provider(admin, "second").json()["id"]

    assert admin.patch(f"{PROVIDERS}/{second}", json={"isDefault": True}).status_code == 200

    assert {p["id"]: p["isDefault"] for p in admin.get(PROVIDERS).json()} == {first: False, second: True}


def test_a_providers_models_can_be_added_changed_and_removed(admin, ollama):
    url = f"{PROVIDERS}/{_new_provider(admin).json()['id']}/models"
    first = admin.post(url, json={"name": "Llama", "modelId": "llama3", "isDefault": True})
    assert first.status_code == 201, first.text
    second = admin.post(url, json={"name": "Qwen", "modelId": "qwen"}).json()

    assert admin.post(url, json={"name": "Again", "modelId": "llama3"}).status_code == 409
    assert admin.patch(f"{url}/{second['id']}", json={"isDefault": True}).status_code == 200
    assert {m["modelId"]: m["isDefault"] for m in admin.get(url).json()} == {"llama3": False, "qwen": True}
    assert admin.delete(f"{url}/{second['id']}").status_code == 204
    assert [m["modelId"] for m in admin.get(url).json()] == ["llama3"]
    assert admin.delete(f"{url}/{second['id']}").status_code == 404


@pytest.mark.parametrize("error", [None, ConnectionError("refused")], ids=["reachable", "unreachable"])
def test_testing_a_provider_reports_success_or_the_error(admin, ollama, error):
    ollama.error = error
    provider_id = _new_provider(admin).json()["id"]

    result = admin.post(f"{PROVIDERS}/{provider_id}/test").json()

    assert result["success"] is (error is None)
    assert result["availableModels"] == ([] if error else ["llama3:8b"])


def test_managing_providers_and_models_needs_admin(team, admin, ollama):  # noqa: F811
    url = f"{PROVIDERS}/{_new_provider(admin).json()['id']}"
    model = admin.post(f"{url}/models", json={"name": "Llama", "modelId": "llama3"}).json()
    calls = [
        ("GET", PROVIDERS, None),
        ("GET", url, None),
        ("PATCH", url, {"name": "x"}),
        ("DELETE", url, None),
        ("POST", f"{url}/test", None),
        ("GET", f"{url}/models", None),
        ("POST", f"{url}/models", {"name": "y", "modelId": "y"}),
        ("PATCH", f"{url}/models/{model['id']}", {"name": "y"}),
        ("DELETE", f"{url}/models/{model['id']}", None),
    ]

    assert _refused_for_editor(team, calls) == []


# ── Installed models and pulls ────────────────────────────────────────


def test_installed_models_lists_what_ollama_has(admin, ollama):
    res = admin.get("/api/ai/installed-models")

    assert res.status_code == 200, res.text
    assert (res.json()["providerType"], res.json()["models"]) == ("ollama", ["llama3:8b"])


def test_installed_models_when_ollama_is_down_is_502(admin, ollama):
    ollama.error = ConnectionError("refused")

    assert admin.get("/api/ai/installed-models").status_code == 502


def test_a_model_pull_runs_in_the_background_and_reports_done(admin, ollama):
    started = admin.post("/api/ai/models/pull", json={"name": "  qwen:7b "})
    assert started.status_code == 202, started.text
    url = f"/api/ai/models/pull/{started.json()['id']}"

    deadline = time.monotonic() + 5
    while not (job := admin.get(url).json())["done"] and time.monotonic() < deadline:
        time.sleep(0.01)

    assert (job["status"], job["name"], ollama.pulled) == ("success", "qwen:7b", ["qwen:7b"])


@pytest.mark.parametrize(
    "method, url, body, expected",
    [("POST", "/api/ai/models/pull", {"name": "  "}, 400), ("GET", "/api/ai/models/pull/unknown", None, 404)],
    ids=["no-name", "unknown-job"],
)
def test_a_bad_pull_request_is_refused(admin, ollama, method, url, body, expected):
    assert admin.request(method, url, json=body).status_code == expected
    assert ollama.pulled == []


def test_managing_models_needs_admin(team, ollama):  # noqa: F811
    calls = [
        ("GET", "/api/ai/installed-models", None),
        ("POST", "/api/ai/models/pull", {"name": "qwen"}),
        ("GET", "/api/ai/models/pull/any", None),
    ]

    assert _refused_for_editor(team, calls) == []
    assert ollama.pulled == []
