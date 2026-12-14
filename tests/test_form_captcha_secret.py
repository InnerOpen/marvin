"""A legacy form's captcha secret is shown only to those who can set it."""

import uuid

import pytest

from marvin.db.models.users.roles import WorkspaceRole
from tests.signed_in import team  # noqa: F401 — fixture

FORMS = "/api/platform/forms"
SETTINGS = {"captchaProvider": "turnstile", "captchaSecretKey": "captcha-secret-value"}


@pytest.fixture
def form_id(team):  # noqa: F811
    body = {"name": "Contact", "slug": f"contact-{uuid.uuid4().hex[:8]}", "schemaJson": {"fields": []}, "settingsJson": SETTINGS}
    res = team.client(WorkspaceRole.ADMIN).post(FORMS, json=body)
    assert res.status_code == 201, res.text
    created = res.json()["id"]
    yield created
    team.client(WorkspaceRole.ADMIN).delete(f"{FORMS}/{created}")


@pytest.mark.parametrize("role", [WorkspaceRole.VIEWER, WorkspaceRole.AUTHOR, WorkspaceRole.EDITOR])
def test_members_below_admin_do_not_get_the_secret(team, form_id, role):  # noqa: F811
    client = team.client(role)
    one = client.get(f"{FORMS}/{form_id}").json()
    listed = next(f for f in client.get(FORMS).json() if f["id"] == form_id)
    assert one["settingsJson"] == listed["settingsJson"] == {"captchaProvider": "turnstile"}


def test_an_admin_still_reads_what_they_set(team, form_id):  # noqa: F811
    client = team.client(WorkspaceRole.ADMIN)
    assert client.get(f"{FORMS}/{form_id}").json()["settingsJson"] == SETTINGS
