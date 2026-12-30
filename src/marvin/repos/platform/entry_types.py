"""Entry type repository."""

from typing import Any

from fastapi import HTTPException, status
from pydantic import UUID4, ValidationError
from sqlalchemy import func
from sqlalchemy.orm import Session

from marvin.core.root_logger import get_logger
from marvin.db.models.platform import Entries, EntryTypes
from marvin.repos.repository_generic import GroupRepositoryGeneric
from marvin.schemas.platform import EntryTypeRead
from marvin.schemas.platform.entry_type_rendering import KNOWN_CORE_RENDERERS, CapabilitiesDefinition, RenderingDefinition
from marvin.schemas.platform.entry_type_schema import EntryTypeSchemaDefinition
from marvin.services.entry_listing import is_listed_type, with_destination_default
from marvin.services.locked_entry_types import lock_reason

logger = get_logger(__name__)


def follow_listing(session, row: EntryTypes, commit: bool = True) -> None:
    """The type became internal (a form now sends its submissions to the Audience) or listed again: its entries' derived
    data follows at once — smart-collection membership (the Inbox folder's count) and, going internal, the AI index —
    instead of waiting for the nightly smart-collection resync (services/entry_listing.py). ``commit=False`` leaves the
    transaction to the caller (a blueprint apply)."""
    from marvin.services.ai.embeddings import purge_embeddings
    from marvin.services.collections.smart_collections import sync_entry

    entries = session.query(Entries).filter(Entries.entry_type_id == row.id).all()
    for entry in entries:
        sync_entry(session, entry.group_id, entry)
        if not is_listed_type(row):
            purge_embeddings(session, entry.group_id, "entry", entry.id)
    if entries:
        session.commit() if commit else session.flush()


_COLUMN_NAMES = {
    "content_schema": "schema_json",
    "rendering": "rendering_json",
    "capabilities": "capabilities_json",
    "recipe": "recipe_json",
    "templates": "templates_json",
    "picture_presets": "picture_presets_json",
}


class EntryTypesRepository(GroupRepositoryGeneric[EntryTypeRead, EntryTypes]):
    """Repository for workspace-scoped and system-level entry types.

    Validates schema_json against EntryTypeSchemaDefinition when creating/updating.

    System entry types (group_id=NULL, is_system=True) are globally available
    to all workspaces and cannot be modified or deleted via standard methods.
    """

    def __init__(self, session: Session, group_id: UUID4 | None) -> None:
        super().__init__(
            session=session,
            primary_key="id",
            sql_model=EntryTypes,
            schema=EntryTypeRead,
            group_id=group_id,
        )

    def _filter_builder(self, **kwargs):
        """
        Override to skip the automatic group_id filter (handled manually via
        _apply_group_filter) while still passing through match-key kwargs
        needed by _query_one for update/delete operations.
        """
        return {**kwargs}

    def _apply_group_filter(self, query):
        """
        Apply custom group_id filter to include both workspace and system types.

        A workspace type shadows a system type of the same slug: when this
        workspace defines its own type for a slug, the same-slug system type is
        excluded so slug resolution is deterministic (the workspace type
        overrides the shared default, the way a local config overrides a global
        one). System types remain visible for slugs the workspace hasn't
        customized.

        Args:
            query: SQLAlchemy query to filter

        Returns:
            Filtered query
        """
        from sqlalchemy import and_, exists, not_, or_
        from sqlalchemy.orm import aliased

        if not self.group_id:
            # No workspace context: only system types are visible.
            return query.filter(self.model.group_id.is_(None))

        query = query.filter(
            or_(
                self.model.group_id == self.group_id,
                self.model.group_id.is_(None),
            )
        )

        # Drop a system row (group_id IS NULL) when this workspace already has
        # its own type with the same slug — the workspace row wins.
        workspace_twin = aliased(self.model)
        shadowed_system = exists().where(
            and_(
                workspace_twin.group_id == self.group_id,
                workspace_twin.slug == self.model.slug,
            )
        )
        return query.filter(not_(and_(self.model.group_id.is_(None), shadowed_system)))

    def page_all(self, pagination, override_schema=None, *, internal=False):
        """Override to add custom group_id filtering for system types."""
        # Get the base query from parent
        eff_schema = override_schema or self.schema
        if not internal:
            self._refuse_unlisted_fields(pagination, eff_schema)
        pagination_params = pagination.model_copy(deep=True)

        base_query = self._query(override_schema=eff_schema, with_options=False)

        # Apply custom group_id filter: workspace types OR system types
        base_query = self._apply_group_filter(base_query)

        # Default ordering
        if not pagination_params.order_by:
            pagination_params.order_by = "sort_order"

        # Apply pagination
        paginated_query, total_count, total_pages = self.add_pagination_to_query(base_query, pagination_params)

        # Apply loader options
        if hasattr(eff_schema, "loader_options") and callable(eff_schema.loader_options):
            final_query_with_options = paginated_query.options(*eff_schema.loader_options())
        else:
            final_query_with_options = paginated_query

        # Execute query
        items = list(self.session.scalars(final_query_with_options).unique())

        # Convert to schemas
        from marvin.schemas.response import PaginationBase

        schema_items = [eff_schema.model_validate(item) for item in items]

        return PaginationBase(
            page=pagination_params.page,
            per_page=pagination_params.per_page,
            total=total_count,
            total_pages=total_pages,
            items=schema_items,
        )

    def get_one(self, value, key=None, any_case=False, override_schema=None):
        """Override to include system types in lookup."""
        eff_schema = override_schema or self.schema
        column = getattr(self.model, key or self.primary_key)

        query = self._query(override_schema=eff_schema)
        query = self._apply_group_filter(query)
        query = query.filter(func.lower(column) == str(value).lower() if any_case else column == value)

        item = self.session.scalars(query).unique().one_or_none()
        return eff_schema.model_validate(item) if item else None

    def multi_query(self, query_by, start=0, limit=None, override_schema=None, order_by=None, order_descending=True):
        """Override to include system types in multi query."""
        eff_schema = override_schema or self.schema

        query = self._query(override_schema=eff_schema)
        query = self._apply_group_filter(query)

        # Apply query_by filters
        for key, value in query_by.items():
            query = query.filter(getattr(self.model, key) == value)

        # Apply ordering
        if order_by:
            order_attr = getattr(self.model, order_by)
            query = query.order_by(order_attr.desc() if order_descending else order_attr.asc())

        # Apply pagination
        if start:
            query = query.offset(start)
        if limit:
            query = query.limit(limit)

        items = list(self.session.scalars(query).unique())
        return [eff_schema.model_validate(item) for item in items]

    @staticmethod
    def _rename_to_columns(data: dict) -> None:
        """Pydantic field names to the columns that hold them."""
        for field, column in _COLUMN_NAMES.items():
            if field in data:
                data[column] = data.pop(field)

    def _validate_schema_json(self, schema_json: dict | None, *, refuse: bool = False, stored: dict | None = None) -> None:
        """Check the field settings. A request (`refuse`: the API and the builder) with settings the server cannot read is refused, naming the
        field and the setting, instead of saving an entry type whose entries then all fail to save. Only problems the stored settings did not already
        have are refused, so a type that is already broken can still be renamed or saved from the builder untouched. Dict callers (seeding,
        blueprints, imports) are only warned, as before: a package from a newer server may name a field type this one does not know, and installing
        it should not fail."""
        if schema_json is None:
            return
        if refuse:
            from marvin.services.entry_type_schema_check import MAX_SHOWN, schema_problems

            problems = schema_problems(schema_json, limit=None)
            if problems and stored is not None:
                already = set(schema_problems(stored, limit=None))
                problems = [line for line in problems if line not in already]
            if problems:
                shown = problems[:MAX_SHOWN] + ([f"and {len(problems) - MAX_SHOWN} more"] if len(problems) > MAX_SHOWN else [])
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid field settings: {'; '.join(shown)}")
        try:
            EntryTypeSchemaDefinition.model_validate(schema_json)
        except ValidationError as e:
            logger.warning("Schema validation warning (unsupported field types will be preserved): %s", e)

    def _validate_rendering_json(self, rendering_json: dict | None) -> None:
        if rendering_json is None:
            return
        try:
            RenderingDefinition.model_validate(rendering_json)
        except ValidationError as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid rendering definition: {e}",
            ) from e

    def _validate_capabilities_json(self, capabilities_json: dict | None) -> None:
        if capabilities_json is None:
            return
        try:
            CapabilitiesDefinition.model_validate(capabilities_json)
        except ValidationError as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid capabilities definition: {e}",
            ) from e

    @staticmethod
    def _validate_match_field(schema_json: dict | None, capabilities_json: dict | None) -> None:
        """A submission ``match_field`` must name a field of the type's own schema — checked against the
        schema being saved, so dropping the field while it's still the match field is refused too."""
        submission = (capabilities_json or {}).get("submission") or {}
        match_field = submission.get("matchField", submission.get("match_field")) if isinstance(submission, dict) else None
        if not match_field:
            return
        keys = {f.get("key") for f in ((schema_json or {}).get("fields") or []) if isinstance(f, dict)}
        if match_field not in keys:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid capabilities definition: submission match field '{match_field}' is not a field of this entry type",
            )

    def _validate_recipe_json(self, recipe_json: dict | None) -> None:
        if recipe_json is None:
            return
        from marvin.schemas.platform.entry_type_recipe import EntryTypeRecipe

        try:
            EntryTypeRecipe.model_validate(recipe_json)
        except ValidationError as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid recipe definition: {e}",
            ) from e

    @staticmethod
    def _checked_templates(templates, schema_json: dict | None, presets=None) -> list[dict] | None:
        """The templates as stored (services/entries/templates.py), checked against the schema and the picture presets they will be stored
        with; 400 naming the template and what is wrong (an unknown variable, a field the type doesn't have, a value that doesn't fit, a
        picture preset the type doesn't have)."""
        from marvin.services.entries.templates import TemplateError, check_templates

        try:
            return check_templates(templates, schema_json, presets)
        except TemplateError as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid templates: {e}") from e

    @staticmethod
    def _checked_presets(presets) -> list[dict] | None:
        """The picture presets as stored (services/assets/picture_presets.py); 400 naming the preset and what is wrong."""
        from marvin.services.assets.picture_presets import PresetError, check_presets

        try:
            return check_presets(presets)
        except PresetError as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid picture presets: {e}") from e

    def _check_kept_templates(self, data_dict: dict, entry_type) -> None:
        schema = data_dict["schema_json"] if "schema_json" in data_dict else entry_type.content_schema
        if "picture_presets_json" in data_dict:
            presets = data_dict["picture_presets_json"]
        else:
            presets = [p.model_dump(mode="json") for p in (entry_type.picture_presets or [])] if entry_type else None
        if "templates_json" in data_dict:
            data_dict["templates_json"] = self._checked_templates(data_dict["templates_json"], schema, presets)
        elif entry_type is not None and entry_type.templates:
            self._checked_templates([t.model_dump() for t in entry_type.templates], schema, presets)

    def _normalize_page_url_pattern(self, data_dict: dict) -> None:
        """Dict callers (seeding, blueprints) bypass the request schema, so normalize here too."""
        if "page_url_pattern" not in data_dict:
            return
        from marvin.services.entry_urls import normalize_page_url_pattern

        try:
            data_dict["page_url_pattern"] = normalize_page_url_pattern(data_dict["page_url_pattern"])
        except ValueError as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid page URL pattern: {e}") from e

    def _check_renderer_warnings(self, data_dict: dict) -> list[str]:
        if not data_dict.get("is_rendered"):
            return []
        rendering_json = data_dict.get("rendering_json")
        if not rendering_json:
            return ["Entry type is marked as rendered but has no rendering configuration"]
        renderer = rendering_json.get("renderer")
        if not renderer:
            return ["Entry type is marked as rendered but has no renderer declared"]
        if renderer not in KNOWN_CORE_RENDERERS:
            return [f"Unknown renderer '{renderer}'. Known core renderers: {', '.join(sorted(KNOWN_CORE_RENDERERS))}"]
        return []

    def create(self, data: Any) -> EntryTypeRead:
        from slugify import slugify

        is_dict_caller = isinstance(data, dict)
        data_dict = data if is_dict_caller else data.model_dump()

        if self.group_id:
            data_dict["group_id"] = self.group_id

        # Auto-generate slug from name if not provided
        if not data_dict.get("slug") and data_dict.get("name"):
            data_dict["slug"] = slugify(data_dict["name"])

        # These columns are NOT NULL; the request schema now defaults them to None (so the
        # generated SDK type marks them optional), so coalesce back to the real defaults here.
        for field, default in (("sort_order", 0), ("is_system", False), ("is_rendered", False)):
            if data_dict.get(field) is None:
                data_dict[field] = default

        self._rename_to_columns(data_dict)

        # Validate JSON fields if provided
        if "schema_json" in data_dict:
            self._validate_schema_json(data_dict["schema_json"], refuse=not is_dict_caller)
        if "rendering_json" in data_dict:
            self._validate_rendering_json(data_dict["rendering_json"])
        if "capabilities_json" in data_dict:
            self._validate_capabilities_json(data_dict["capabilities_json"])
            if isinstance(data_dict["capabilities_json"], dict):  # a new form defaults to the Audience: unlisted
                data_dict["capabilities_json"] = with_destination_default(None, data_dict["capabilities_json"])
        if "recipe_json" in data_dict:
            self._validate_recipe_json(data_dict["recipe_json"])
        self._validate_match_field(data_dict.get("schema_json"), data_dict.get("capabilities_json"))
        if "picture_presets_json" in data_dict:
            data_dict["picture_presets_json"] = self._checked_presets(data_dict["picture_presets_json"])
        if "templates_json" in data_dict:
            data_dict["templates_json"] = self._checked_templates(
                data_dict["templates_json"], data_dict.get("schema_json"), data_dict.get("picture_presets_json")
            )
        self._normalize_page_url_pattern(data_dict)

        warnings = self._check_renderer_warnings(data_dict)
        result = super().create(data_dict)
        if warnings:
            result.warnings = warnings
        return result

    def update(self, match_value: Any, new_data: Any, match_key: str | None = None) -> EntryTypeRead:
        entry_type = self._visible_or_404(match_value, match_key)
        self._refuse_locked(entry_type)
        if entry_type.is_system and entry_type.group_id is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="System entry types cannot be modified.",
            )

        is_dict_caller = isinstance(new_data, dict)
        data_dict = new_data if is_dict_caller else new_data.model_dump(exclude_unset=True)

        # Don't auto-regenerate slug on update - slugs should remain stable once created
        # to avoid breaking references in entries and external integrations
        data_dict.pop("slug", None)

        self._rename_to_columns(data_dict)

        # Validate JSON fields if provided
        if "schema_json" in data_dict:
            self._validate_schema_json(data_dict["schema_json"], refuse=not is_dict_caller, stored=entry_type.content_schema)
        if "rendering_json" in data_dict:
            self._validate_rendering_json(data_dict["rendering_json"])
        if "capabilities_json" in data_dict:
            self._validate_capabilities_json(data_dict["capabilities_json"])
            if isinstance(data_dict["capabilities_json"], dict):  # changing a form's destination sets `listed` (a default)
                data_dict["capabilities_json"] = with_destination_default(entry_type.capabilities, data_dict["capabilities_json"])
        if "recipe_json" in data_dict:
            self._validate_recipe_json(data_dict["recipe_json"])
        if "schema_json" in data_dict or "capabilities_json" in data_dict:
            # Either side may change alone, so check the pair as it will be stored.
            self._validate_match_field(
                data_dict["schema_json"] if "schema_json" in data_dict else entry_type.content_schema,
                data_dict["capabilities_json"] if "capabilities_json" in data_dict else entry_type.capabilities,
            )
        if "picture_presets_json" in data_dict:
            data_dict["picture_presets_json"] = self._checked_presets(data_dict["picture_presets_json"])
        if "templates_json" in data_dict or (("schema_json" in data_dict or "picture_presets_json" in data_dict) and entry_type.templates):
            # Any side may change alone (a field the templates fill can't be dropped, nor a preset one names), so check them as they will be stored.
            self._check_kept_templates(data_dict, entry_type)
        self._normalize_page_url_pattern(data_dict)

        warnings = self._check_renderer_warnings(data_dict)
        data_dict.pop("group_id", None)
        row = self._query_one(match_value=match_value, match_key=match_key)
        was_listed = is_listed_type(row)
        result = super().update(match_value, data_dict, match_key=match_key)
        if row is not None and is_listed_type(row) != was_listed:
            self._follow_listing(row)
        if warnings:
            result.warnings = warnings
        return result

    def _visible_or_404(self, value: Any, match_key: str | None) -> EntryTypeRead:
        """The type being written, among those this workspace sees. The base write path finds rows without the
        workspace filter (see `_filter_builder`), so another workspace's type must be stopped here."""
        entry_type = self.get_one(value, match_key)
        if entry_type is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Entry type not found.")
        return entry_type

    @staticmethod
    def _refuse_locked(entry_type) -> None:
        """A type a feature is built on (services/locked_entry_types.py) is never edited or deleted here."""
        reason = entry_type and lock_reason(entry_type.slug, entry_type.group_id)
        if reason:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=reason)

    def _follow_listing(self, row: EntryTypes) -> None:
        follow_listing(self.session, row)

    def delete(self, value: Any, match_key: str | None = None) -> EntryTypeRead:
        entry_type = self._visible_or_404(value, match_key)
        self._refuse_locked(entry_type)
        if entry_type.is_system and entry_type.group_id is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="System entry types cannot be deleted.",
            )

        entry_count = self._count_entries_with_attribute("entry_type_id", value)
        if entry_count:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Entry type is in use by entries and cannot be deleted.",
            )
        return super().delete(value, match_key=match_key)

    def _count_entries_with_attribute(self, attribute_name: str, attr_match: Any | None = None) -> int:
        count_query = self.session.query(Entries).filter(getattr(Entries, attribute_name) == attr_match)
        if self.group_id:
            count_query = count_query.filter(Entries.group_id == self.group_id)
        return count_query.count()
