"""`validate_definition` names a `${…}` that cannot read anything (audit 2026-12-28, Jared's "Propose"): a word a workflow does not have
(`${inputs.quality}` for `${input.quality}`), an input a manual trigger does not declare, a step id no step has. Warnings only."""

import pytest

from marvin.services.automation.validation import validate_definition, variable_issues


def _manual(*steps, inputs=None, **extra):
    inputs = inputs if inputs is not None else [{"name": "quality", "type": "text", "label": "Quality"}]
    return {"trigger": {"type": "manual", "inputs": inputs}, "actions": list(steps), **extra}


def _set(value, **extra):
    return {"kind": "entry", "op": "set_metadata", "metadata": {"x": value}, **extra}


def _said(definition):
    return [i["message"] for i in variable_issues(definition)]


@pytest.mark.parametrize(
    "value, word",
    [("${inputs.quality}", "inputs"), ("${banana.quality}", "banana"), ("${previus.summary}", "previus")],
)
def test_a_first_word_a_workflow_does_not_have_is_named(value, word):
    [said] = _said(_manual(_set(value)))
    assert f"“{word}”" in said and "can't read" in said


def test_it_suggests_the_word_it_probably_meant():
    assert "Did you mean “input”?" in _said(_manual(_set("${inputs.quality}")))[0]
    assert "Did you mean “previous”?" in _said(_manual(_set("${previus.summary}")))[0]


def test_a_word_with_no_close_match_lists_what_a_workflow_can_read():
    assert "It can read:" in _said(_manual(_set("${banana.quality}")))[0]


def test_an_input_the_trigger_does_not_declare_is_named_with_the_closest_one():
    [said] = _said(_manual(_set("${input.qualty}")))
    assert "“qualty”" in said and "Did you mean “quality”?" in said


def test_a_step_id_no_step_has_is_named():
    [said] = _said(_manual(_set("${steps.nope.output.x}"), {"kind": "entry", "op": "set_data", "id": "fetch", "data": {"a": "b"}}))
    assert "“nope”" in said and "no step has that id" in said


def test_text_with_several_templates_names_each_wrong_one_once():
    said = _said(_manual(_set("${inputs.a} and ${inputs.a} and ${input.quality} and ${banana.b}")))
    assert len(said) == 2


def test_the_issue_is_a_warning_with_the_step_and_its_path():
    [issue] = variable_issues(_manual(_set("ok"), _set("${inputs.quality}")))
    assert issue["level"] == "warning" and issue["where"] == "action" and issue["index"] == 1 and issue["path"] == "actions[1]"


def test_it_is_part_of_validate_definition():
    assert any("inputs" in i["message"] for i in validate_definition(_manual(_set("${inputs.quality}"))))


def test_a_step_a_repeat_holds_is_reached_once_with_its_outer_index():
    repeat = {"kind": "repeat", "for_each": "${steps.people.output.rows}", "as": "person", "steps": [_set("${inputs.quality}")]}
    [issue] = variable_issues(_manual({"kind": "entry", "op": "set_data", "id": "people", "data": {"a": "b"}}, repeat))
    assert issue["index"] == 1 and issue["path"] == "actions[1].steps[0]"


def test_the_on_failure_steps_are_read_too():
    [issue] = variable_issues({**_manual(_set("ok")), "on_failure": [_set("${inputs.quality}")]})
    assert issue["where"] == "on_failure"


@pytest.mark.parametrize(
    "value",
    [
        "${input.quality}",
        "${entry.title|truncate:20}",
        "${steps.fetch.output.rows.0.id}",
        "${steps.0.output.id}",
        "${previous.summary}",
        "${vars.SHOP_URL}",
        "${site.url}/x",
        '${event.payload.a|default:"b|c"}',
        "${error.message}",
        "${depth}",
        "{{SHOP_URL}} and {{name}}",
        '${input.hidden|default:"marvin"}',  # an input an API caller may pass without the Run form asking: the default says so
        '${steps.maybe.output.x|default:"-"}',
        "no template here",
        "$5 and ${ not an expression",
    ],
)
def test_what_can_be_read_is_left_alone(value):
    definition = _manual(_set(value), {"kind": "entry", "op": "set_data", "id": "fetch", "data": {"a": "b"}})
    assert _said(definition) == []


def test_a_repeat_names_its_own_loop_word_and_each_has_its_counters():
    repeat = {"kind": "repeat", "for_each": "${entry.data.list}", "as": "person", "steps": [_set("${person.name} ${each.number}")]}
    assert _said(_manual(repeat)) == []
    plain = {"kind": "repeat", "for_each": "${entry.data.list}", "steps": [_set("${item.name}")]}  # `as` defaults to item
    assert _said(_manual(plain)) == []


def test_a_workflow_that_declares_no_inputs_is_not_checked_for_input_names():
    assert _said(_manual(_set("${input.anything}"), inputs=[])) == []


def test_a_target_is_read_too():
    definition = {**_manual(_set("ok")), "target": {"entity": "entry", "query": {"slug": "${inputs.quality}"}}}
    [issue] = variable_issues(definition)
    assert issue["where"] == "target" and "inputs" in issue["message"]


@pytest.mark.parametrize("definition", [None, {}, {"actions": "nonsense"}, {"actions": [None, 3, {}]}, {"trigger": None}])
def test_odd_definitions_do_not_raise(definition):
    assert isinstance(variable_issues(definition), list)


def test_every_recipe_core_ships_reads_only_what_a_workflow_has():
    from marvin.services.automation import recipes

    workflows = [item["id"] for item in recipes.catalogue()["recipes"] if item.get("shape") == "workflow"]
    assert len(workflows) > 20, "the catalogue was really walked"
    wrong = {recipe_id: [i["message"] for i in variable_issues(recipes.load_recipe(recipe_id)["definition"])] for recipe_id in workflows}
    assert not {k: v for k, v in wrong.items() if v}, wrong
