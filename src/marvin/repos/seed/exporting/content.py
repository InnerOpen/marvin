"""Exports a workspace's content."""

from typing import Any

from marvin.repos.seed import bundle_status
from marvin.repos.seed.bundle_columns import export_columns


class ContentExport:
    """Collections, tags, entry types, entries and resources, with what joins them."""

    def _export_collections(self) -> list[dict[str, Any]]:
        """Export all collections.

        Returns:
            List of collection dicts in seed format
        """
        collections = self.repos.collections.get_all(
            limit=None,  # Get all
            order_by="sort_order",
        )

        from marvin.db.models.platform import Collections

        return [{"slug": coll.slug, **export_columns(self.repos.session.get(Collections, coll.id), "collections")} for coll in collections]

    def _export_tags(self) -> list[dict[str, Any]]:
        """Export the workspace tag vocabulary (slug is the identity; name + color for display).

        Per-entry membership is exported as a slug list on each entry (see _export_entries), so a
        restore can recreate the vocabulary and relink entries without losing display names/colors.
        """
        tags = self.repos.tags.get_all(limit=None, order_by="slug")
        return [{"name": tag.name, "slug": tag.slug, "color": tag.color} for tag in tags]

    def _export_entry_types(self, include_system: bool) -> list[dict[str, Any]]:
        """Export entry types.

        Args:
            include_system: Whether to include system entry types

        Returns:
            List of entry type dicts in seed format
        """
        # Get all entry types (includes workspace and system types via repository filters)
        entry_types = self.repos.entry_types.get_all(
            limit=None,  # Get all
            order_by="sort_order",
        )

        from marvin.db.models.platform import EntryTypes

        return [
            {"slug": et.slug, **export_columns(self.repos.session.get(EntryTypes, et.id), "entry_types")}
            for et in entry_types
            if include_system or et.group_id is not None  # system types only when asked for
        ]

    def _export_entries(self) -> list[dict[str, Any]]:
        """Export all entries with their collection assignments.

        Returns:
            List of entry dicts in seed format
        """
        entries = self.repos.entries.get_all(
            limit=None,  # Get all
            order_by="slug",
        )

        exported = []
        for entry in entries:
            # Get entry type
            entry_type = self.repos.entry_types.get_one(entry.entry_type_id)
            if not entry_type:
                self.logger.warning(f"Entry type not found for entry: {entry.slug}")
                self.incomplete.append(bundle_status.gap("entry", entry.slug, "its entry type was not found"))
                continue

            # Get collection assignments
            collections_data = self._get_entry_collections(entry.id)

            entry_dict = {
                "entryType": entry_type.slug,
                "title": entry.title,
                "slug": entry.slug,
                "status": entry.status,
                "summary": entry.summary,
                "description": entry.description,
                "data": entry.data_json,
                "metadataJson": entry.metadata_json,
                "publishedAt": entry.published_at.isoformat() if entry.published_at else None,
                "publishAt": entry.publish_at.isoformat() if entry.publish_at else None,
                "expireAt": entry.expire_at.isoformat() if entry.expire_at else None,
            }

            # Add entryTypeScope if using a system type (for explicit re-import)
            if entry_type.group_id is None:
                entry_dict["entryTypeScope"] = "system"

            # Only add collections array if there are any
            if collections_data:
                entry_dict["collections"] = collections_data

            assets_data = self._get_entry_assets(entry.id)
            if assets_data:
                entry_dict["assets"] = assets_data

            resources_data = self._get_entry_resources(entry.id)
            if resources_data:
                entry_dict["resources"] = resources_data

            # Tag membership as a slug list — EntryRead.tags is already the slug list (see T4);
            # resolved against the exported vocabulary on import.
            tag_slugs = list(entry.tags or [])
            if tag_slugs:
                entry_dict["tags"] = tag_slugs

            exported.append(entry_dict)

        return exported

    def _get_entry_collections(self, entry_id: str) -> list[dict[str, Any]]:
        """Get collection assignments for an entry.

        Args:
            entry_id: UUID of the entry

        Returns:
            List of {slug: str, order: int, role?: str, metadataJson?: dict} dicts
        """
        from marvin.db.models.platform import EntryCollections

        # Query junction table
        assignments = self.repos.session.query(EntryCollections).filter(EntryCollections.entry_id == entry_id).all()

        collections_data = []
        for assignment in assignments:
            # Get collection to get its slug
            collection = self.repos.collections.get_one(assignment.collection_id)
            if collection:
                entry_collection = {"slug": collection.slug, "order": assignment.sort_order}
                if assignment.role:
                    entry_collection["role"] = assignment.role
                if assignment.metadata_json:
                    entry_collection["metadataJson"] = assignment.metadata_json
                collections_data.append(entry_collection)

        return collections_data

    def _get_entry_assets(self, entry_id: str) -> list[dict[str, Any]]:
        """Get asset assignments for an entry.

        Args:
            entry_id: UUID of the entry

        Returns:
            List of {slug, position, role, ...} dicts
        """
        from marvin.db.models.platform import EntryAssets

        assignments = self.repos.session.query(EntryAssets).filter(EntryAssets.entry_id == entry_id).order_by(EntryAssets.position).all()

        assets_data = []
        for assignment in assignments:
            asset = self.repos.assets.get_one(assignment.asset_id)
            if asset:
                entry_asset = {"slug": asset.slug, "position": assignment.position}
                if assignment.role:
                    entry_asset["role"] = assignment.role
                if assignment.metadata_json:
                    entry_asset["metadataJson"] = assignment.metadata_json
                assets_data.append(entry_asset)

        return assets_data

    def _get_entry_resources(self, entry_id: str) -> list[dict[str, Any]]:
        """Get resource assignments for an entry.

        Args:
            entry_id: UUID of the entry

        Returns:
            List of {slug, position, role, ...} dicts
        """
        from marvin.db.models.platform import EntryResources

        assignments = self.repos.session.query(EntryResources).filter(EntryResources.entry_id == entry_id).order_by(EntryResources.position).all()

        resources_data = []
        for assignment in assignments:
            resource = self.repos.resources.get_one(assignment.resource_id)
            if resource:
                entry_resource = {"slug": resource.slug, "position": assignment.position}
                if assignment.role:
                    entry_resource["role"] = assignment.role
                if assignment.metadata_json:
                    entry_resource["metadataJson"] = assignment.metadata_json
                resources_data.append(entry_resource)

        return resources_data

    def _export_resources(self) -> list[dict[str, Any]]:
        """Export all resources.

        Returns:
            List of resource dicts in seed format
        """
        resources = self.repos.resources.get_all(
            limit=None,
            order_by="slug",
        )

        from marvin.db.models.platform import Resources

        exported = []
        for resource in resources:
            resource_dict = {
                **export_columns(self.repos.session.get(Resources, resource.id), "resources"),
                "name": resource.name,
                "slug": resource.slug,
                "resourceType": resource.resource_type,
            }

            if resource.description:
                resource_dict["description"] = resource.description
            if resource.url:
                resource_dict["url"] = resource.url
            if resource.external_id:
                resource_dict["externalId"] = resource.external_id
            if resource.metadata_json:
                resource_dict["metadataJson"] = resource.metadata_json
            tag_slugs = list(getattr(resource, "tags", None) or [])
            if tag_slugs:
                resource_dict["tags"] = tag_slugs

            exported.append(resource_dict)

        return exported
