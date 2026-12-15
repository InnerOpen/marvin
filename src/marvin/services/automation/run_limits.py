"""How long a workflow may be and how long an approval waits: the built-in limits and a workspace's own."""

MAX_ACTIONS = 10  # per-automation guardrail against a runaway pipeline
MAX_ACTIONS_CAP = 25  # the most a workspace may raise it to (Settings → General → Workflows)
DEFAULT_APPROVAL_HOURS = 72


def _prefs_value(session, group_id, column: str):
    from marvin.db.models.groups.preferences import GroupPreferencesModel

    if session is None or group_id is None:
        return None
    return session.query(getattr(GroupPreferencesModel, column)).filter(GroupPreferencesModel.group_id == group_id).scalar()


def _whole(value) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def workflow_max_steps(session, group_id) -> int:
    """Steps a workflow runs before it stops in this workspace: its own setting (clamped to 1-25), else MAX_ACTIONS."""
    value = _whole(_prefs_value(session, group_id, "workflow_max_steps"))
    return max(1, min(value, MAX_ACTIONS_CAP)) if value else MAX_ACTIONS


def approval_default_hours(session, group_id) -> int:
    """Hours an approval waits when its step sets none: the workspace's setting (clamped to 1-720), else 72."""
    value = _whole(_prefs_value(session, group_id, "approval_expires_hours"))
    return max(1, min(value, 720)) if value else DEFAULT_APPROVAL_HOURS
