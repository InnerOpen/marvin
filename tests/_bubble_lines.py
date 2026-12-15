"""Fixtures and helpers that several test modules share, first written for ``test_bubble_lines``."""

from marvin.services.ai.base import CompletionResult


def _reply(**over) -> dict:
    lines = {
        "greetings": ["Well hello there. What can I help you with today?", "Come on in. What are we working on?", "Good to see you. Ask away."],
        "taglines": ["here whenever you need me", "one thing at a time", "no question too small"],
        "thinking": ["Let me take a look.", "Give me just a moment.", "Working on it, dear."],
        "errors": ["Oh, that didn't go right.", "Something went sideways."],
        "emotes": ["*smiles warmly*", "*pours sweet tea*", "*nods kindly*"],
    }
    return {**lines, **over}


class FakeProvider:
    provider_type = "openai"

    def __init__(self, reply=None, error: Exception | None = None):
        self.reply = reply if reply is not None else _reply()
        self.error = error
        self.calls: list[list] = []

    def execute_operation(self, messages, model, output_schema, options=None):
        self.calls.append(messages)
        if self.error:
            raise self.error
        return self.reply, CompletionResult(content="", prompt_tokens=900, completion_tokens=300, total_tokens=1200, model=model)
