"""A list route's ``limit`` has a ceiling (audit B6-20): the log and history routes used to take any number."""

import pytest

from marvin.app import app

BOUNDED = [
    ("get", "/api/groups/webhooks/log"),
    ("get", "/api/groups/webhooks/{item_id}/logs"),
    ("get", "/api/admin/scheduled-tasks/log"),
    ("get", "/api/admin/scheduled-tasks/{task_id}/history"),
    ("get", "/api/platform/scheduled-tasks/log"),
]


def _limit(path: str, method: str) -> dict:
    spec = app.openapi()["paths"]
    assert path in spec, f"{path} moved: update this list"
    [param] = [p for p in spec[path][method]["parameters"] if p["name"] == "limit"]
    return param["schema"]


@pytest.mark.parametrize(("method", "path"), BOUNDED)
def test_the_limit_is_bounded(method, path):
    schema = _limit(path, method)
    assert schema["minimum"] == 1 and schema["maximum"] == 1000


def test_the_automation_run_detail_names_its_retry_model_apart_from_the_integration_one():
    schemas = app.openapi()["components"]["schemas"]
    assert "ExecutionRetryRead" in schemas and "IntegrationRetryRead" in schemas
    assert not [name for name in schemas if name.endswith("__IntegrationRetryRead")]
