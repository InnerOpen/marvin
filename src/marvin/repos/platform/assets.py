"""Assets repository."""

from typing import Any

from pydantic import UUID4
from sqlalchemy.orm import Session

from marvin.db.models.platform import Assets, AssetTags
from marvin.repos.platform._suggestions import TaggedSuggestionMixin
from marvin.repos.repository_generic import GroupRepositoryGeneric
from marvin.schemas.platform import AssetRead


class AssetsRepository(TaggedSuggestionMixin, GroupRepositoryGeneric):
    """Repository for managing assets."""

    tag_junction = AssetTags
    tag_fk = "asset_id"
    item_type = "asset"

    def __init__(self, session: Session, group_id: UUID4 | None) -> None:
        super().__init__(
            session=session,
            primary_key="id",
            sql_model=Assets,
            schema=AssetRead,
            group_id=group_id,
        )

    def create(self, data: Any) -> AssetRead:
        asset = super().create(data)
        self._resync_membership(asset.id)  # asset_type-target smart collections
        return asset

    def update(self, match_value: Any, new_data: Any, match_key: str | None = None) -> AssetRead:
        # Assets are created via upload; tags are applied here (PATCH) or via the attach endpoint.
        data_dict = new_data if isinstance(new_data, dict) else new_data.model_dump(exclude_unset=True)
        tag_ids = data_dict.pop("tag_ids", None)
        asset = super().update(match_value, data_dict, match_key=match_key)
        if tag_ids is not None:
            self._replace_tags(asset.id, tag_ids)
            asset = self.get_one(asset.id)
        self._resync_membership(asset.id)
        return asset
