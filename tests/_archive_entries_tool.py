"""Fixtures and helpers that several test modules share, first written for ``test_archive_entries_tool``."""

from marvin.services.ai.base import AIProvider, CompletionResult


class _Provider(AIProvider):
    provider_type = "fake"
    display_name = "Fake"
    supports_tool_calls = True

    def __init__(self, results):
        self._results = list(results)
        self.seen_tools: list = []
        self.seen_messages: list = []

    def complete_with_tools(self, messages, model, tools, options=None, tool_choice="auto"):
        self.seen_tools.append(tools)
        self.seen_messages.append(list(messages))
        return self._results.pop(0)

    def complete(self, messages, model, options=None):  # pragma: no cover
        raise NotImplementedError

    def complete_structured(self, messages, model, output_schema, options=None):  # pragma: no cover
        raise NotImplementedError

    def list_models(self):  # pragma: no cover
        return []

    def test_connection(self):  # pragma: no cover
        return True, ""


def _result(content="", tool_calls=None):
    return CompletionResult(content=content, prompt_tokens=1, completion_tokens=1, total_tokens=2, model="m", tool_calls=tool_calls or [])
