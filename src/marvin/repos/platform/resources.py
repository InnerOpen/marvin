"""Resources repository."""

from typing import Any

from pydantic import UUID4
from sqlalchemy.orm import Session

from marvin.db.models.platform import Resources, ResourceTags
from marvin.repos.platform._suggestions import TaggedSuggestionMixin
from marvin.repos.repository_generic import GroupRepositoryGeneric
from marvin.schemas.platform import ResourceRead


class ResourcesRepository(TaggedSuggestionMixin, GroupRepositoryGeneric):
    """Repository for managing resources."""

    tag_junction = ResourceTags
    tag_fk = "resource_id"
    item_type = "resource"

    def __init__(self, session: Session, group_id: UUID4 | None) -> None:
        super().__init__(
            session=session,
            primary_key="id",
            sql_model=Resources,
            schema=ResourceRead,
            group_id=group_id,
        )

    def create(self, data: Any) -> ResourceRead:
        data_dict = data if isinstance(data, dict) else data.model_dump()
        tag_ids = data_dict.pop("tag_ids", None)
        resource = super().create(data_dict)
        if tag_ids:
            self._replace_tags(resource.id, tag_ids)
            resource = self.get_one(resource.id)
        self._resync_membership(resource.id)
        return resource

    def update(self, match_value: Any, new_data: Any, match_key: str | None = None) -> ResourceRead:
        data_dict = new_data if isinstance(new_data, dict) else new_data.model_dump(exclude_unset=True)
        tag_ids = data_dict.pop("tag_ids", None)
        resource = super().update(match_value, data_dict, match_key=match_key)
        if tag_ids is not None:
            self._replace_tags(resource.id, tag_ids)
            resource = self.get_one(resource.id)
        self._resync_membership(resource.id)
        return resource
