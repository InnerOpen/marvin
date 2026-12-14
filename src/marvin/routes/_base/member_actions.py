"""Adding, re-roling and removing a workspace's members, for both the admin and the platform routes.

The two controllers keep their own paths, gates and docstrings; the rules and the events live here once.
"""

from typing import ClassVar

from fastapi import HTTPException, status
from pydantic import UUID4

from marvin.db.models.users.roles import WorkspaceRole
from marvin.schemas.user.user import PrivateUser, WorkspaceMembershipRead
from marvin.schemas.workspace import WorkspaceMemberCreate, WorkspaceMemberUpdate
from marvin.services.event_bus_service.event_types import EventMemberData, EventOperation, EventTypes


class MemberActions:
    """Mixed into a signed-in user's controller. `member_events_source` is the `integration_id` its events carry."""

    member_events_source: ClassVar[str]  # ClassVar: @controller turns any other annotation into a request parameter

    def _membership_or_404(self, workspace_id: UUID4, user_id: UUID4) -> WorkspaceMembershipRead:
        membership = self.repos.workspace_members.get_membership(user_id, workspace_id)
        if not membership:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"User {user_id} is not a member of workspace {workspace_id}.")
        return membership

    def _refuse_losing_the_last_owner(self, workspace_id: UUID4, action: str) -> None:
        if self.repos.workspace_members.count_workspace_owners(workspace_id) <= 1:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail=f"Cannot {action} the last OWNER. Promote another member to OWNER first."
            )

    def _announce_member(
        self,
        event_type: EventTypes,
        operation: EventOperation,
        *,
        workspace_id: UUID4,
        user_id: UUID4,
        username: str,
        full_name: str | None,
        role: WorkspaceRole,
        message: str,
        actor: PrivateUser,
        previous_role: WorkspaceRole | None = None,
    ) -> None:
        workspace = self.repos.groups.get_one(workspace_id)
        data = {"previous_role": previous_role.value} if previous_role else {}
        self.event_bus.dispatch(
            integration_id=self.member_events_source,
            group_id=workspace_id,
            event_type=event_type,
            document_data=EventMemberData(
                operation=operation,
                workspace_id=workspace_id,
                workspace_name=workspace.name if workspace else None,
                user_id=user_id,
                username=username,
                user_full_name=full_name,
                role=role.value,
                **data,
            ),
            message=message,
            user_id=actor.id,  # who did it; the member is the subject
            entity_id=user_id,
            entity_type="member",
        )

    def _add_member(self, workspace_id: UUID4, data: WorkspaceMemberCreate, actor: PrivateUser) -> WorkspaceMembershipRead:
        # Nobody grants a role above their own (the invitation rule): an ADMIN cannot make an OWNER.
        self.checks.can_manage_members(workspace_id, granting=data.workspace_role)

        user = self.repos.users.get_one(data.user_id)
        if not user:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"User with ID {data.user_id} not found.")
        if not self.repos.groups.get_one(workspace_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Workspace with ID {workspace_id} not found.")
        if self.repos.workspace_members.get_membership(data.user_id, workspace_id):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"User {user.username} is already a member of this workspace.")

        result = self.repos.workspace_members.add_member(user_id=data.user_id, workspace_id=workspace_id, role=data.workspace_role)
        self.session.commit()

        self._announce_member(
            EventTypes.member_added,
            EventOperation.create,
            workspace_id=workspace_id,
            user_id=data.user_id,
            username=user.username,
            full_name=user.full_name,
            role=data.workspace_role,
            message=f"User {user.username} added to workspace with role {data.workspace_role.value}",
            actor=actor,
        )
        return result

    def _change_member_role(self, workspace_id: UUID4, user_id: UUID4, data: WorkspaceMemberUpdate, actor: PrivateUser) -> WorkspaceMembershipRead:
        membership = self._membership_or_404(workspace_id, user_id)
        if user_id == actor.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="You cannot change your own role. Ask another admin to update your permissions."
            )
        # Neither the role the member holds nor the new one may be above the caller's: an ADMIN cannot touch an OWNER.
        self.checks.can_manage_members(workspace_id, granting=membership.workspace_role)
        self.checks.can_manage_members(workspace_id, granting=data.workspace_role)
        previous_role = membership.workspace_role
        if previous_role == WorkspaceRole.OWNER and data.workspace_role != WorkspaceRole.OWNER:
            self._refuse_losing_the_last_owner(workspace_id, "demote")

        updated = self.repos.workspace_members.update_role(user_id=user_id, workspace_id=workspace_id, new_role=data.workspace_role)
        if not updated:  # checked above; defensive
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Membership not found.")
        self.session.commit()

        username = updated.user.username if updated.user else str(user_id)
        self._announce_member(
            EventTypes.member_role_changed,
            EventOperation.update,
            workspace_id=workspace_id,
            user_id=user_id,
            username=username,
            full_name=updated.user.full_name if updated.user else None,
            role=data.workspace_role,
            previous_role=previous_role,
            message=f"User {username} role changed from {previous_role.value} to {data.workspace_role.value}",
            actor=actor,
        )
        return updated

    def _remove_member(self, workspace_id: UUID4, user_id: UUID4, actor: PrivateUser) -> dict:
        membership = self._membership_or_404(workspace_id, user_id)
        if user_id == actor.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You cannot remove yourself from the workspace. Use the 'leave workspace' endpoint instead.",
            )
        # Nobody removes a member who ranks above them: an ADMIN cannot remove an OWNER.
        self.checks.can_manage_members(workspace_id, granting=membership.workspace_role)
        if membership.workspace_role == WorkspaceRole.OWNER:
            self._refuse_losing_the_last_owner(workspace_id, "remove")

        # Read before removing: the membership carries the user.
        username = membership.user.username if membership.user else str(user_id)
        full_name = membership.user.full_name if membership.user else None
        role = membership.workspace_role

        if not self.repos.workspace_members.remove_member(user_id, workspace_id):  # checked above; defensive
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Membership not found.")
        self.session.commit()

        self._announce_member(
            EventTypes.member_removed,
            EventOperation.delete,
            workspace_id=workspace_id,
            user_id=user_id,
            username=username,
            full_name=full_name,
            role=role,
            message=f"User {username} removed from workspace",
            actor=actor,
        )
        return {"status": "ok", "message": "Workspace member removed successfully"}
