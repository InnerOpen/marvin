"""
This module defines the FastAPI controller for managing group-specific preferences
within the Marvin application.

It provides endpoints for retrieving and updating workspace site settings
via group preferences.
"""

from functools import cached_property

from fastapi import APIRouter, HTTPException, status
from pydantic import UUID4

from marvin.db.models.users.roles import WORKSPACE_ROLE_HIERARCHY, PlatformRole
from marvin.routes._base import MarvinCrudRoute
from marvin.routes._base.base_controllers import BaseUserController
from marvin.routes._base.controller import controller
from marvin.schemas.group.preferences import (
    GroupPreferencesRead,
    GroupPreferencesUpdate,
)
from marvin.schemas.group.site_links import SiteLinksStatus
from marvin.schemas.platform.submission_protection import (
    SubmissionProtectionOverride,
    SubmissionProtectionSettings,
    SubmissionProtectionStatus,
    resolve_submission_protection,
)
from marvin.services.platform_settings import SUBMISSION_PROTECTION_KEY, PlatformSettingsService

# APIRouter for group preferences
router = APIRouter(prefix="/groups/{group_id}/preferences", route_class=MarvinCrudRoute)


@controller(router)
class GroupPreferencesController(BaseUserController):
    """
    Controller for managing workspace site settings via group preferences.

    Provides endpoints for getting and updating workspace preferences including
    site configuration fields. Requires user authentication and appropriate
    workspace access for all operations.
    """

    @cached_property
    def repo(self):
        """
        Provides a cached instance of the group preferences repository.

        Raises:
            Exception: If no user is logged in.

        Returns:
            The group preferences repository instance.
        """
        if not self.user:
            raise Exception("No user is logged in. This should be caught by user dependency.")
        return self.repos.group_preferences

    @router.get("", response_model=GroupPreferencesRead, summary="Get Workspace Preferences")
    def get_preferences(self, group_id: UUID4) -> GroupPreferencesRead:
        """
        Get workspace preferences including site settings.

        Retrieves all preference settings for the specified workspace, including
        site configuration fields like title, tagline, logo, etc.

        Args:
            group_id: The UUID of the workspace

        Returns:
            GroupPreferencesRead: The complete preferences including site settings

        Raises:
            HTTPException: 404 if workspace not found or user lacks access
            HTTPException: 403 if user doesn't have access to this workspace
        """
        # Verify user has access to this workspace
        if not self._user_has_workspace_access(group_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have access to this workspace.",
            )

        # Get the preferences for this group
        # Query by group_id using filter
        preferences = self.repos.groups.get_one(group_id)

        if not preferences or not preferences.preferences:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Workspace not found: {group_id}",
            )

        return preferences.preferences

    @router.get(
        "/submission-protection",
        response_model=SubmissionProtectionStatus,
        summary="Get Submission Protection (platform defaults, workspace override, effective)",
    )
    def get_submission_protection(self, group_id: UUID4) -> SubmissionProtectionStatus:
        """Workspace members can read the merged policy; it is edited through PATCH on the preferences
        (`submission_protection_json`) and the platform defaults through the admin API."""
        if not self._user_has_workspace_access(group_id):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not a member of this workspace")
        platform = PlatformSettingsService(self.session).get(SUBMISSION_PROTECTION_KEY)
        prefs = self.repo.get_one(group_id, "group_id")
        override = (prefs.submission_protection_json if prefs else None) or {}
        return SubmissionProtectionStatus(
            platform_defaults=SubmissionProtectionSettings.model_validate(platform or {}),
            workspace_override=SubmissionProtectionOverride.model_validate(override),
            effective=resolve_submission_protection(platform, override),
        )

    @router.get("/trash", summary="Get Trash auto-empty (platform default, workspace override, effective)")
    def get_trash_settings(self, group_id: UUID4) -> dict:
        """How long the Trash keeps entries: `{platform_default_days, workspace_override_days, effective_days}`
        (0 = until someone empties it; a null override inherits the platform default). Members read it; the
        override is set through PATCH on the preferences (`trash_auto_empty_days`)."""
        if not self._user_has_workspace_access(group_id):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not a member of this workspace")
        from marvin.services.entries.trash import auto_empty_status

        return auto_empty_status(self.session, group_id)

    @router.get("/site-links", response_model=SiteLinksStatus, summary="Check the workspace's site links setup")
    def get_site_links(self, group_id: UUID4) -> SiteLinksStatus:
        """What keeps entry links (`entry.url`, the AI tools' `url`, "View on site") from working: no site address (Canonical
        URL), or a publishable entry type without a page URL pattern. Reads settings only, no network. Members may read it."""
        if not self._user_has_workspace_access(group_id):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not a member of this workspace")
        from marvin.services.site_links import site_links_problems

        problems = site_links_problems(self.session, group_id)
        return SiteLinksStatus(ok=not problems, problems=problems)

    @router.post("/site-links/probe", response_model=SiteLinksStatus, summary="Fetch one published entry's link per entry type")
    def probe_site_links(self, group_id: UUID4) -> SiteLinksStatus:
        """Fetches one published entry per entry type at its public link (the guarded HTTP client, a short timeout) and
        reports each that doesn't answer 200. Makes outbound requests, so it runs on request (ADMIN/OWNER) and is not part of
        the plain check."""
        if not self._user_has_admin_access(group_id):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You must be a workspace ADMIN or OWNER to probe site links.")
        from marvin.services.site_links import probe_site_links

        problems = probe_site_links(self.session, group_id)
        return SiteLinksStatus(ok=not problems, problems=problems)

    @router.patch("", response_model=GroupPreferencesRead, summary="Update Workspace Preferences and Settings")
    def update_preferences(self, group_id: UUID4, data: GroupPreferencesUpdate) -> GroupPreferencesRead:
        """
        Update workspace preferences (requires ADMIN or OWNER role).

        Updates preference settings for the specified workspace. All fields are optional
        for partial updates. Site configuration fields include title, tagline, logo, etc.

        Args:
            group_id: The UUID of the workspace
            data: The preference fields to update

        Returns:
            GroupPreferencesRead: The updated preferences

        Raises:
            HTTPException: 404 if workspace not found
            HTTPException: 403 if user doesn't have ADMIN/OWNER access
        """
        # Verify user has admin/owner access to this workspace
        if not self._user_has_admin_access(group_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You must be a workspace ADMIN or OWNER to update preferences.",
            )

        # Get existing workspace
        workspace = self.repos.groups.get_one(group_id)

        if not workspace:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Workspace not found: {group_id}",
            )

        # Get or create preferences model from database
        from marvin.db.models.groups.preferences import GroupPreferencesModel

        preferences_model = self.session.query(GroupPreferencesModel).filter_by(group_id=group_id).first()

        if not preferences_model:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Preferences not found for workspace {group_id}",
            )

        # Extract data dict for processing
        data_dict = data.model_dump(exclude_unset=True)

        # A new name (or slug) renames the workspace itself, the way the admin route does: the old slug stays
        # resolvable as an alias. (`workspace` above is a read schema — setting fields on it saved nothing.)
        workspace_fields: dict[str, str] = {}
        new_name, new_slug = data_dict.pop("name", None), data_dict.pop("slug", None)
        if new_name is not None or new_slug is not None:
            from marvin.db.models.groups.groups import Groups
            from marvin.services.group.workspace_rename import WorkspaceRenameError, rename_workspace

            group_model = self.session.get(Groups, group_id)
            try:
                renamed = rename_workspace(self.session, group_model, name=new_name or group_model.name, slug=new_slug)
            except WorkspaceRenameError as e:
                self.session.rollback()
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e)) from e
            workspace_fields = {"name": renamed.name, "slug": renamed.slug}

        # Update preference fields from remaining data
        for field, value in data_dict.items():
            if hasattr(preferences_model, field) and field not in ["id", "group_id"]:
                setattr(preferences_model, field, value)

        # Track which fields were changed for the event
        changed_fields = list(data_dict.keys())
        if workspace_fields:
            changed_fields.extend(workspace_fields.keys())

        # Commit changes
        self.session.commit()
        self.session.refresh(preferences_model)

        # Convert model to schema for return
        from marvin.schemas.group.preferences import GroupPreferencesRead

        result = GroupPreferencesRead.model_validate(preferences_model)

        # Dispatch workspace_settings_changed event
        from marvin.services.event_bus_service.event_types import EventOperation, EventTypes, EventWorkspaceSettingsData

        self.event_bus.dispatch(
            integration_id="workspace_preferences",
            group_id=group_id,
            event_type=EventTypes.workspace_settings_changed,
            document_data=EventWorkspaceSettingsData(
                operation=EventOperation.update,
                workspace_id=group_id,
                changed_fields=changed_fields,
            ),
            message=f"Workspace settings updated: {', '.join(changed_fields)}",
            user_id=self.user.id if self.user else None,
            entity_id=group_id,
            entity_type="workspace",
        )

        return result

    def _user_has_workspace_access(self, group_id: UUID4) -> bool:
        """
        Check if the current user has access to the specified workspace.

        Users have access if they are:
        - A SUPER_ADMIN
        - A member of the workspace

        Args:
            group_id: The UUID of the workspace to check

        Returns:
            bool: True if user has access, False otherwise
        """
        # SUPER_ADMIN has access to all workspaces
        if self.user.platform_role == PlatformRole.SUPER_ADMIN:
            return True

        # Check if user is a member of this workspace
        # Note: This assumes user.workspace_memberships relationship exists
        # If not, we need to query the workspace_members table directly
        return any(membership.group_id == group_id for membership in self.user.workspace_memberships)

    def _user_has_admin_access(self, group_id: UUID4) -> bool:
        """
        Check if the current user has admin/owner access to the specified workspace.

        Users have admin access if they are:
        - A SUPER_ADMIN
        - An OWNER or ADMIN of the workspace

        Args:
            group_id: The UUID of the workspace to check

        Returns:
            bool: True if user has admin access, False otherwise
        """
        # SUPER_ADMIN has access to all workspaces
        if self.user.platform_role == PlatformRole.SUPER_ADMIN:
            return True

        # Check if user is an ADMIN or OWNER of this workspace
        for membership in self.user.workspace_memberships:
            if membership.group_id == group_id:
                # WORKSPACE_ROLE_HIERARCHY maps the role enum to a rank: OWNER=5, ADMIN=4
                return WORKSPACE_ROLE_HIERARCHY.get(membership.workspace_role, 0) >= 4

        return False
