"""A `person` field names a workspace member. The content validator only checks the shape (a UUID); whether that user belongs to the workspace is a
question for the database, asked here when an entry is saved.

Only a person who is **newly chosen** is checked. One who is already in the entry and has since left the workspace stays put (the form shows them as
a former member), so an entry is never locked against edits because someone left.
"""

from typing import Any

from pydantic import UUID4
from sqlalchemy import select
from sqlalchemy.orm import Session

from marvin.db.models.users.workspace_members import WorkspaceMembers
from marvin.schemas.platform.entry_type_schema import EntryTypeSchemaDefinition, PersonFieldSchema
from marvin.services.people import person_id


def not_a_member(
    session: Session, group_id: UUID4 | None, schema: EntryTypeSchemaDefinition, data: dict[str, Any], before: dict[str, Any] | None
) -> str | None:
    """The message for the first newly chosen person who is not a member of this workspace, or None when there is none."""
    for field in schema.fields:
        if not isinstance(field, PersonFieldSchema):
            continue
        value = data.get(field.key)
        user_id = person_id(value)
        if user_id is None or value == (before or {}).get(field.key):
            continue
        member = session.execute(
            select(WorkspaceMembers.id).where(WorkspaceMembers.group_id == group_id, WorkspaceMembers.user_id == user_id).limit(1)
        ).first()
        if member is None:
            return f"Field '{field.key}': that person is not a member of this workspace"
    return None
