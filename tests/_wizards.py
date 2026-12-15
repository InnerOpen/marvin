"""Fixtures and helpers that several test modules share, first written for ``test_wizards``."""

import copy

WIZARD = {
    "title": "Narrate a story",
    "description": "World, story, script, characters.",
    "steps": [
        {"id": "world", "kind": "choose", "title": "World", "as": "world", "entry_type": "world", "create": {"fields": ["name"]}},
        {
            "id": "story",
            "kind": "choose",
            "title": "Story",
            "as": "story",
            "entry_type": "story",
            "scope": {"world": "${world}"},
            "create": {"fields": ["premise"], "data": {"world": "${world}", "status": "draft"}},
        },
        {
            "id": "how",
            "kind": "option",
            "title": "Start from",
            "as": "input",
            "options": [{"value": "script", "label": "A script"}, {"value": "none", "label": "Nothing yet"}],
        },
        {
            "id": "script",
            "kind": "upload",
            "title": "Upload the script",
            "entry": "story",
            "mode": "text",
            "field": "script",
            "accept": [".fountain", ".txt"],
            "when": {"ctx": "input", "op": "eq", "value": "script"},
        },
        {
            "id": "cut",
            "kind": "run",
            "title": "Cut the beats",
            "workflow": "kit-mark-sold",
            "inputs": {"story": "${story}", "mode": "refresh"},
            "button": "Cut the beats",
        },
        {
            "id": "cast",
            "kind": "list",
            "title": "Characters",
            "entry_type": "cast-member",
            "parent_field": "story",
            "parent": "story",
            "columns": ["role", "speaker"],
        },
        {"id": "form", "kind": "form", "title": "Details", "entry": "story", "fields": ["premise", "setting"]},
        {
            "id": "troupe",
            "kind": "gallery",
            "title": "Troupe",
            "entry_type": "actor",
            "parent": "world",
            "parent_field": "world",
            "picture": "general_view",
            "subtitle": "build",
            "badges": ["status"],
            "add": {"fields": ["age", "build"], "data": {"world": "${world}"}},
            "upload": {"field": "general_view"},
            "generate": {
                "workflow": "kit-mark-sold",
                "inputs": {"world": "${world}", "brief": "${brief}"},
                "button": "Make one",
                "prompt": {"name": "brief", "label": "Who"},
            },
        },
        {
            "id": "ready",
            "kind": "review",
            "title": "Ready?",
            "checks": [
                {
                    "label": "Has characters",
                    "query": {"entry_type": "cast-member", "fields": {"story": "${story}"}},  # noqa: E501
                    "op": "gte",
                    "value": 1,
                    "step": "cast",
                }
            ],
        },
    ],
}


def _wizard_blueprint(slug="narrate", payload=None) -> dict:
    return {"kind": "wizard", "slug": slug, "name": "Narrate a story", "payload": copy.deepcopy(payload or WIZARD)}
