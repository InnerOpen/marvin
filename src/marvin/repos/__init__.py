"""Repository layer: `AllRepositories` is the entry point.

Repositories exist only for entities with real write invariants (entries, entry types, collections, assets,
resources, tags, users, groups, tokens, scheduled tasks). Everything else queries the session directly. A
repository must not import from `services/` or `routes/`. The full rule, with the reasoning and what to do
when unsure, is in the README under "Data access: repositories or the session".
"""

from .repository_factory import AllRepositories

__all__ = ["AllRepositories"]
