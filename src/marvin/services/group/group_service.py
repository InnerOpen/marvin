"""Creating a workspace together with its preferences row."""

from marvin.repos.all_repositories import get_repositories
from marvin.repos.repository_factory import AllRepositories
from marvin.schemas.group import GroupCreate, GroupRead
from marvin.schemas.group.preferences import GroupPreferencesCreate


def create_group(repos: AllRepositories, group_data: GroupCreate, prefs_data: GroupPreferencesCreate | None = None) -> GroupRead:
    """Create a group and its preferences (the defaults when ``prefs_data`` is None; its ``group_id`` is overwritten
    with the new group's). ``repos`` is not scoped to a group."""
    group = repos.groups.create(group_data)

    if prefs_data is None:
        prefs_data = GroupPreferencesCreate(group_id=group.id)
    else:
        prefs_data.group_id = group.id

    # group_preferences is a group-scoped repository, so it needs one scoped to the new group
    group.preferences = get_repositories(repos.session, group_id=group.id).group_preferences.create(prefs_data)
    return group
