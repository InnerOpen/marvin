"""Platform endpoint: the people a `person` entry-type field can offer, the members of the current workspace, by name only."""

from fastapi import APIRouter
from pydantic import UUID4
from sqlalchemy import func, select

from marvin.db.models.users.users import Users
from marvin.db.models.users.workspace_members import WorkspaceMembers
from marvin.routes._base import BaseUserController, controller
from marvin.schemas._marvin import _MarvinModel

router = APIRouter(prefix="/people")

MAX_PEOPLE = 500


class PersonOption(_MarvinModel):
    """One member of the workspace, as a person field offers them: their user id and the name to show. No email, no role."""

    id: UUID4
    name: str


@controller(router)
class PeopleController(BaseUserController):
    """The workspace's members, for the person picker."""

    @router.get("", response_model=list[PersonOption], summary="People a person field can offer")
    def list_people(self) -> list[PersonOption]:
        """The members of the current workspace, by name (their full name, or their username when they have none), A to Z. Any member of the
        workspace may read it, since the entry form needs it to offer the choice; an email address or a role is never part of it. At most 500."""
        if self.group_id is None:
            return []
        name = func.coalesce(func.nullif(func.trim(Users.full_name), ""), func.nullif(func.trim(Users.username), ""))
        rows = self.repos.session.execute(
            select(Users.id, name)
            .join(WorkspaceMembers, WorkspaceMembers.user_id == Users.id)
            .where(WorkspaceMembers.group_id == self.group_id)
            .order_by(func.lower(name), Users.id)
            .limit(MAX_PEOPLE)
        ).all()
        return [PersonOption(id=user_id, name=shown or "A member") for user_id, shown in rows]
