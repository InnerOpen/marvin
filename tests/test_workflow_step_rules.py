"""One walker reads a workflow's conditions, the way the matcher does, and one list says what a container step can't hold."""

import uuid

import pytest

from marvin.services.automation.actions.base import AutomationActionError, run_action
from marvin.services.automation.matcher import condition_leaves


def test_condition_leaves_walks_groups_and_lists_with_their_paths():
    leaf = {"field": "a", "op": "eq"}
    node = [{"any": [leaf, {"not": {"all": [leaf]}}]}, leaf]

    assert [path for path, _ in condition_leaves(node, "conditions")] == [
        "conditions[0].any[0]",
        "conditions[0].any[1].not.all[0]",
        "conditions[1]",
    ]


def test_a_field_beside_a_group_is_not_a_condition():
    """The matcher reads such a node as the group, so no check may report on the field it never compares."""
    node = {"field": "ignored", "op": "nonsense", "all": [{"field": "real"}]}

    assert [leaf["field"] for _, leaf in condition_leaves(node)] == ["real"]


@pytest.mark.parametrize("kind", ["wait", "approval", "repeat", "parallel"])
def test_a_stored_repeat_cannot_hold_what_the_model_refuses(kind):
    """A definition that skipped the model is still refused: a parallel step inside a repeat used to run."""
    step = {"kind": "repeat", "for_each": "a,b", "steps": [{"kind": kind}]}

    with pytest.raises(AutomationActionError, match=f"a repeat can't hold a {kind} step"):
        run_action(None, uuid.uuid4(), step, {"steps": {}}, authorizer_role=99)
