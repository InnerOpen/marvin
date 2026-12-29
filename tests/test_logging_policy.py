"""The AI execution logging policy: (log_inputs, log_outputs) from the workspace's logging_config, read from a real settings row.

Defaults preserve prior behaviour: outputs logged, inputs not.
"""

from types import SimpleNamespace

import pytest

from marvin.db.models.groups.ai_settings import WorkspaceAISettingsModel
from marvin.routes.ai.operations_controller import AIOperationsController
from marvin.services.ai.executions import logging_policy
from tests._workspaces import throwaway_workspace


@pytest.fixture
def ws(db_session):
    with throwaway_workspace(db_session, "logpol") as workspace:
        yield workspace


def _with_config(db_session, ws, logging_config):
    db_session.add(WorkspaceAISettingsModel(session=db_session, group_id=ws.gid, logging_config=logging_config))
    db_session.commit()


@pytest.mark.parametrize(
    ("logging_config", "expected"),
    [
        (None, (False, True)),  # unset: outputs logged, inputs not
        ({}, (False, True)),
        ({"log_inputs": True}, (True, True)),  # opt in to input logging
        ({"log_outputs": False}, (False, False)),  # opt out of output logging
        ({"log_inputs": True, "log_outputs": False}, (True, False)),
    ],
)
def test_the_policy_reads_the_workspaces_logging_config(db_session, ws, logging_config, expected):
    _with_config(db_session, ws, logging_config)
    assert logging_policy(db_session, ws.gid) == expected


def test_a_workspace_with_no_settings_row_uses_the_defaults(db_session, ws):
    assert logging_policy(db_session, ws.gid) == (False, True)


def test_another_workspaces_config_is_not_read(db_session, ws):
    with throwaway_workspace(db_session, "logpol-other") as other:
        _with_config(db_session, other, {"log_inputs": True, "log_outputs": False})
        assert logging_policy(db_session, ws.gid) == (False, True)
        assert logging_policy(db_session, other.gid) == (True, False)


def test_a_run_controller_asks_the_same_policy(db_session, ws):
    _with_config(db_session, ws, {"log_inputs": True})
    run = SimpleNamespace(session=db_session, group_id=ws.gid)
    assert AIOperationsController._logging_policy(run) == (True, True)
