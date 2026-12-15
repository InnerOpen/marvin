"""Values the run engine and the routes share."""

from marvin.services.ai.operations.base import AGENT_SURFACES

PERSON_SOURCES = frozenset({"agent", "editor", *AGENT_SURFACES})
"""Where a person talks to an agent (the Social Battery scores these): the bubble, the Ask page, the editor, a chat as a
person. MCP and API tokens' automations are not a person's mood, and a hand-off child never scores (its parent's message
already did)."""


# `thread_id` value that asks a run to open a fresh thread (see AIAgentRequest.thread_id).
NEW_THREAD = "new"


# A delegated (hand-off) run's tool budget: the router asked for `max_steps` or this default, capped —
# a hand-off nests the child's model calls inside the parent's request.
DELEGATED_MAX_STEPS = 6


DELEGATED_MAX_STEPS_CAP = 8
