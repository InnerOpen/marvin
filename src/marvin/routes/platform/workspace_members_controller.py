"""
Platform endpoints for managing workspace members.

Provides workspace member management for regular users (not admin):
- Listing workspace members
- Adding users to workspaces
- Updating member roles
- Removing members from workspaces

Requires workspace ADMIN/OWNER role for most operations.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import UUID4

from marvin.core.dependencies import require_workspace_admin, require_workspace_member
from marvin.routes._base import BaseUserController, controller
from marvin.routes._base.member_actions import MemberActions
from marvin.schemas.user.user import PrivateUser, WorkspaceMembershipRead
from marvin.schemas.workspace import WorkspaceMemberCreate, WorkspaceMemberUpdate

router = APIRouter(prefix="/workspaces/{workspace_id}/members")


@controller(router)
class WorkspaceMembersController(MemberActions, BaseUserController):
    """Controller for workspace member management endpoints."""

    member_events_source = "workspace_management"

    @router.get("", response_model=list[WorkspaceMembershipRead], summary="List Workspace Members")
    def list_workspace_members(
        self,
        workspace_id: UUID4,
        _user: PrivateUser = Depends(require_workspace_admin()),
    ) -> list[WorkspaceMembershipRead]:
        """
        List all members of a workspace.

        Requires workspace ADMIN or OWNER role.

        Args:
            workspace_id: The workspace to query
            _user: Authenticated user with admin permissions (injected by dependency)

        Returns:
            List of workspace memberships with user details
        """
        return self.repos.workspace_members.get_members_by_workspace(workspace_id)

    @router.post("", response_model=WorkspaceMembershipRead, status_code=status.HTTP_201_CREATED, summary="Add Workspace Member")
    def add_workspace_member(
        self,
        workspace_id: UUID4,
        data: WorkspaceMemberCreate,
        current_user: PrivateUser = Depends(require_workspace_admin()),
    ) -> WorkspaceMembershipRead:
        """
        Add a user to a workspace with a specific role.

        Requires workspace ADMIN or OWNER role.

        Args:
            workspace_id: The workspace to add the user to
            data: User ID and role to assign
            current_user: Authenticated user with admin permissions

        Raises:
            HTTPException: 404 if user or workspace not found
            HTTPException: 409 if user is already a member (unique constraint violation)

        Returns:
            The created workspace membership
        """
        return self._add_member(workspace_id, data, current_user)

    @router.get("/{user_id}", response_model=WorkspaceMembershipRead, summary="Get Workspace Member")
    def get_workspace_member(
        self,
        workspace_id: UUID4,
        user_id: UUID4,
        _user: PrivateUser = Depends(require_workspace_member()),
    ) -> WorkspaceMembershipRead:
        """
        Get details of a specific workspace member.

        Any workspace member can view other members.

        Args:
            workspace_id: The workspace
            user_id: The user to look up
            _user: Authenticated workspace member (any role)

        Raises:
            HTTPException: 404 if membership not found

        Returns:
            The workspace membership details
        """
        membership = self.repos.workspace_members.get_membership(user_id, workspace_id)
        if not membership:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"User {user_id} is not a member of workspace {workspace_id}.")

        return membership

    @router.put("/{user_id}", response_model=WorkspaceMembershipRead, summary="Update Member Role")
    def update_workspace_member_role(
        self,
        workspace_id: UUID4,
        user_id: UUID4,
        data: WorkspaceMemberUpdate,
        current_user: PrivateUser = Depends(require_workspace_admin()),
    ) -> WorkspaceMembershipRead:
        """
        Update a workspace member's role.

        Requires workspace ADMIN or OWNER role.

        Validations:
        - Cannot change your own role (prevents self-lockout)
        - Cannot demote the last OWNER (prevents workspace lockout)

        Args:
            workspace_id: The workspace
            user_id: The user whose role to update
            data: The new role to assign
            current_user: Authenticated admin user

        Raises:
            HTTPException: 404 if membership not found
            HTTPException: 403 if trying to change own role
            HTTPException: 403 if trying to demote the last OWNER

        Returns:
            The updated membership
        """
        return self._change_member_role(workspace_id, user_id, data, current_user)

    @router.delete("/{user_id}", summary="Remove Workspace Member")
    def remove_workspace_member(
        self,
        workspace_id: UUID4,
        user_id: UUID4,
        current_user: PrivateUser = Depends(require_workspace_admin()),
    ) -> dict:
        """
        Remove a user from a workspace.

        Requires workspace ADMIN or OWNER role.

        Validations:
        - Cannot remove yourself (use "leave workspace" endpoint instead)
        - Cannot remove the last OWNER (prevents workspace lockout)

        Args:
            workspace_id: The workspace
            user_id: The user to remove
            current_user: Authenticated admin user

        Raises:
            HTTPException: 404 if membership not found
            HTTPException: 403 if trying to remove yourself
            HTTPException: 403 if trying to remove the last OWNER
        """
        return self._remove_member(workspace_id, user_id, current_user)
