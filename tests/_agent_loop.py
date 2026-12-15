"""Fixtures and helpers that several test modules share, first written for ``test_agent_loop``."""

from marvin.services.ai.base import AIProvider, CompletionResult


class ScriptedProvider(AIProvider):
    """Returns a pre-scripted CompletionResult per complete_with_tools call; records each call."""

    provider_type = "fake"
    display_name = "Fake"
    supports_tool_calls = True

    def __init__(self, results):
        self._results = list(results)
        self.calls = []  # list of (messages, tool_choice)

    def complete_with_tools(self, messages, model, tools, options=None, tool_choice="auto"):
        self.calls.append((list(messages), tool_choice))
        return self._results.pop(0)

    # unused abstract surface
    def complete(self, messages, model, options=None):  # pragma: no cover
        raise NotImplementedError

    def complete_structured(self, messages, model, output_schema, options=None):  # pragma: no cover
        raise NotImplementedError

    def list_models(self):  # pragma: no cover
        return []

    def test_connection(self):  # pragma: no cover
        return True, ""


def _result(content="", tool_calls=None, pt=5, ct=3):
    return CompletionResult(
        content=content,
        prompt_tokens=pt,
        completion_tokens=ct,
        total_tokens=pt + ct,
        model="m",
        tool_calls=tool_calls or [],
    )
