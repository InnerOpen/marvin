"""The agent run engine behind /api/ai, one mixin of AIOperationsController per concern.

``loop`` runs a turn; ``delegation`` hands it to another agent; ``parked`` resumes one that waits for approval. The
rest is what they use: ``access``, ``providers``, ``specs``, ``prompting``, ``mood``, ``entity_context``,
``tool_binding``, ``thread_book``, ``bookkeeping``, ``write_back`` and ``events``.
"""
