# ruff: noqa: F811 — `workspace` is a fixture
"""Fixtures and helpers that several test modules share, first written for ``test_automation_attention``."""

import uuid

from marvin.db.models.groups.integrations import IntegrationModel


def _integration(session, gid, enabled=True):
    row = IntegrationModel(session=session, group_id=gid, provider="acme", name="Acme", slug=f"acme-{uuid.uuid4().hex[:4]}", enabled=enabled)
    session.add(row)
    session.commit()
    return row
