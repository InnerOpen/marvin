"""A provider's `check` message may quote the credential it was given (Apprise names the URLs it cannot parse): what is
stored on the connection and returned is scrubbed of it, as a failed run's error is."""

import uuid
from types import SimpleNamespace

import pytest

pytest.importorskip("marvin_integration_sdk", reason="integrations SDK not installed (optional feature)")

from fastapi.testclient import TestClient  # noqa: E402
from marvin_integration_sdk import INTEGRATION_REGISTRY, CredentialField, IntegrationProvider  # noqa: E402

from marvin.app import app  # noqa: E402
from marvin.core.dependencies import get_current_user  # noqa: E402
from marvin.db.models.groups import Groups  # noqa: E402
from marvin.db.models.groups.integrations import IntegrationModel  # noqa: E402
from marvin.db.models.groups.secrets import WorkspaceSecret  # noqa: E402
from marvin.db.models.users.roles import WorkspaceRole  # noqa: E402
from tests._users import member_of  # noqa: E402

BASE = "/api/groups/integrations"
BAD_URL = "tgram:/token-marker-0123456789/chat"


class _Echoes(IntegrationProvider):
    slug = "test_echoes"
    name = "Echoes"
    credentials = (CredentialField(key="url", label="URL(s)", required=True),)

    def check(self, ctx):
        bad = [u for u in ctx.secret.splitlines() if "://" not in u]
        return ("error", f"Invalid URL(s): {', '.join(bad)}") if bad else ("ok", None)


@pytest.fixture
def admin(db_session, monkeypatch):
    monkeypatch.setitem(INTEGRATION_REGISTRY, _Echoes.slug, _Echoes())
    gid = uuid.uuid4()
    group = Groups(session=db_session, name=f"redact-{gid.hex[:8]}", slug=f"redact-{gid.hex[:8]}")
    group.id = gid
    db_session.add(group)
    db_session.commit()
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=uuid.uuid4(),
        group_id=gid,
        active_group_id=gid,
        admin=False,
        is_superuser=False,
        full_name="Admin",
        **member_of(gid, WorkspaceRole.ADMIN),
    )
    yield SimpleNamespace(client=TestClient(app), gid=gid)
    app.dependency_overrides.pop(get_current_user, None)
    db_session.rollback()
    for model in (IntegrationModel, WorkspaceSecret):
        db_session.query(model).filter(model.group_id == gid).delete()
    db_session.query(Groups).filter(Groups.id == gid).delete()
    db_session.commit()


def test_a_check_message_quoting_the_credential_is_neither_stored_nor_returned(admin, db_session):
    body = {"provider": _Echoes.slug, "name": "Echo", "credential": f"json://example.com\n{BAD_URL}"}
    created = admin.client.post(BASE, json=body)
    assert created.status_code in (200, 201), created.text
    checked = admin.client.post(f"{BASE}/{created.json()['id']}/check")

    assert checked.status_code == 200, checked.text
    assert checked.json()["lastError"] == "Invalid URL(s): [redacted]"
    assert "token-marker" not in created.text
    db_session.expire_all()
    assert "token-marker" not in db_session.query(IntegrationModel).filter(IntegrationModel.group_id == admin.gid).one().last_error
