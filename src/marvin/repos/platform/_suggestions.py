"""Shared AI write-back staging for entity repositories.

Any repo whose model has a `suggestion_json` column (entries, assets, resources) mixes this in to
get the stage / apply / clear trio. `apply_fields` — how a proposed {target: value} map is written
onto the entity — differs for entries (JSON paths, resource links); assets and resources share
`TaggedSuggestionMixin`.
"""

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

    from pydantic import UUID4
    from sqlalchemy.orm import Session


class SuggestionWritebackMixin:
    """stage / apply / clear the entity's pending `suggestion_json`.

    Requires the host repo to provide `self.session`, `self.model` (with a `suggestion_json`
    column), `self.get_one`, and an `apply_fields(entity_id, {target: value})` method.
    """

    # Provided by the host repository (declared here so the mixin type-checks in isolation).
    if TYPE_CHECKING:
        session: Session
        model: type[Any]

        # Signature mirrors RepositoryGeneric.get_one so the two base classes stay
        # compatible when a repo mixes both in.
        def get_one(self, value: Any, key: str | None = None, any_case: bool = False, override_schema: Any = None) -> Any: ...
        def apply_fields(self, entity_id: Any, fields: dict) -> None: ...

    def _apply_tag_names(self, entity: Any, names: Any, link: "Callable[[Any], Any]") -> None:
        """Find-or-create each tag name (in the entity's workspace, by slug) and link it with `link(tag_id)`.

        Additive (union with existing tags): generate-tags SUGGESTS tags, it doesn't replace the curated set. No-op for
        a non-list value.
        """
        if not isinstance(names, list | tuple):
            return
        from marvin.repos.all_repositories import get_repositories

        tags = get_repositories(self.session, group_id=entity.group_id).tags
        have = {t.slug for t in entity.tags}
        for raw in names:
            tag = tags.find_or_create(str(raw))
            if tag is None or tag.slug in have:
                continue
            self.session.add(link(tag.id))
            have.add(tag.slug)

    def stage_suggestion(self, entity_id: Any, fields: dict) -> None:
        """Merge proposed fields into the entity's pending suggestion_json (for later review)."""
        obj = self.session.get(self.model, entity_id)
        if not obj:
            return
        staged = dict(obj.suggestion_json or {})
        staged.update(fields)
        obj.suggestion_json = staged
        self.session.commit()

    def apply_suggestion(self, entity_id: Any):
        """Apply the staged suggestion_json onto the entity and clear it."""
        obj = self.session.get(self.model, entity_id)
        if not obj:
            return None
        if obj.suggestion_json:
            self.apply_fields(entity_id, {k: v for k, v in obj.suggestion_json.items() if k != "_meta"})
            obj.suggestion_json = None
            self.session.commit()
        return self.get_one(entity_id)

    def clear_suggestion(self, entity_id: Any):
        """Discard the staged suggestion_json without applying it."""
        obj = self.session.get(self.model, entity_id)
        if obj and obj.suggestion_json is not None:
            obj.suggestion_json = None
            self.session.commit()
        return self.get_one(entity_id)


class TaggedSuggestionMixin(SuggestionWritebackMixin):
    """Tags, smart-collection membership and write-back for assets and resources.

    The host names its tag junction (`tag_junction`), the junction's column for the item (`tag_fk`) and the item's
    smart-collection target (`item_type`).
    """

    tag_junction: "type[Any]"
    tag_fk: str
    item_type: str

    def _resync_membership(self, item_id: "UUID4") -> None:
        """Re-evaluate the item against its smart collections (tags / type)."""
        from marvin.services.collections.smart_collections import sync_item

        item = self.session.get(self.model, item_id)
        if item and sync_item(self.session, item.group_id, item, self.item_type):
            self.session.commit()

    def _replace_tags(self, item_id: "UUID4", tag_ids: "list[UUID4]") -> None:
        """Replace all tags on the item (empty list clears them)."""
        self.session.query(self.tag_junction).filter(getattr(self.tag_junction, self.tag_fk) == item_id).delete()
        for tag_id in dict.fromkeys(tag_ids or []):
            self.session.add(self.tag_junction(**{self.tag_fk: item_id, "tag_id": tag_id}))
        self.session.commit()

    def apply_fields(self, entity_id: Any, fields: dict) -> None:
        """Apply a {target: value} map onto the item and commit.

        Targets: the special "tags" target (find-or-create + link, unioned), a "metadata_json.<key>" path, or a real
        column (e.g. "alt_text"/"description"). Unknown targets are ignored (so a generate-summary "summary" target on
        a resource, which has no summary column, is a no-op).
        """
        item = self.session.get(self.model, entity_id)
        if not item:
            return
        columns = {c.key for c in self.model.__table__.columns}
        for target, value in fields.items():
            if target == "_meta":
                continue
            if target == "tags":
                self._apply_tag_names(item, value, lambda tag_id: self.tag_junction(**{self.tag_fk: item.id, "tag_id": tag_id}))
            elif target.startswith("metadata_json."):
                meta = dict(item.metadata_json or {})
                meta[target.split(".", 1)[1]] = value
                item.metadata_json = meta
            elif target in columns:
                setattr(item, target, value)
        self.session.commit()
