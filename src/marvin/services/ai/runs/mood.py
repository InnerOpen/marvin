"""The Social Battery, as a run reads it."""

from marvin.schemas.group.ai_execution import AIAgentRequest

from .constants import PERSON_SOURCES


class RunMood:
    """How the agent feels about the caller, for one run."""

    # ── The Social Battery (services/ai/mood.py) ─────────────────────────

    def _mood_settings(self, spec) -> dict | None:
        """The MoodSettings a run with `spec` scores by, or None while the workspace keeps the Social Battery off."""
        from marvin.services.ai.mood import effective_settings

        row = self._ai_settings_row()
        if row is None or not getattr(row, "mood_enabled", False):
            return None
        return effective_settings(getattr(row, "mood", None), getattr(spec, "mood", None))

    def _ai_settings_row(self):
        from marvin.db.models.groups.ai_settings import WorkspaceAISettingsModel

        return self.session.query(WorkspaceAISettingsModel).filter_by(group_id=self.group_id).first()

    def _mood_for_run(self, spec, body: AIAgentRequest):
        """Score the person's message on this agent's meter and return its state, or None when the meter is off, the
        caller isn't a person at a chat surface, or scoring failed (never the run's failure)."""
        from marvin.services.ai import mood

        if body.source not in PERSON_SOURCES or getattr(self.user, "id", None) is None:
            return None
        settings = self._mood_settings(spec)
        if settings is None:
            return None
        try:
            assistant_name, _ = self._persona()
            names = tuple(n for n in (assistant_name, getattr(spec, "name", None)) if n)
            return mood.score(self.session, self.group_id, self.user.id, spec.slug, settings, body.message, names=names)
        except Exception as e:  # noqa: BLE001 — flavour must never break the help
            self.session.rollback()
            self.logger.warning("social battery: scoring failed for %s: %s", spec.slug, e)
            return None
