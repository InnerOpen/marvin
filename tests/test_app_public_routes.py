"""The public `/api/app` routes."""


def test_the_health_check_is_never_cached(client):
    res = client.get("/api/app/health")

    assert res.status_code == 200
    assert res.headers["Cache-Control"] == "no-store"


def test_only_a_super_admin_clears_the_settings_cache(client):
    assert client.post("/api/app/about/clear-cache").status_code == 401
