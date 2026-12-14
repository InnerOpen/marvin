"""Definition checks read the steps a repeat or a parallel step holds, not only the top level."""

from marvin.services.automation.validation import query_issues, unattended_trash_issues, when_issues

TRASH = {"kind": "entry", "op": "trash"}


def _sweep(*actions):
    return {"trigger": {"type": "schedule", "cron": "0 3 * * *"}, "target": {"entity": "entry", "query": {}}, "actions": list(actions)}


def test_a_trash_step_inside_a_container_is_still_an_unattended_sweep():
    parallel = {"kind": "parallel", "branches": [{"steps": [TRASH]}]}
    repeat = {"kind": "repeat", "steps": [TRASH]}

    assert [i["index"] for i in unattended_trash_issues(_sweep(parallel, repeat))] == [0, 1]


def test_an_unknown_query_key_inside_a_container_is_named_with_its_path():
    collect = {"kind": "collect", "query": {"stauts": "published"}}

    issues = query_issues(_sweep({"kind": "repeat", "steps": [collect]}))

    assert [i["path"] for i in issues] == ["actions[0].steps[0].query.stauts"]


def test_an_inner_when_that_reads_a_step_that_has_not_run_is_flagged():
    inner = {"kind": "webhook", "when": [{"field": "steps.later.output", "op": "exists"}]}

    assert [i["path"] for i in when_issues(_sweep({"kind": "repeat", "steps": [inner]}))] == ["actions[0].steps[0].when"]
