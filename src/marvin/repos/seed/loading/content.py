"""Restores a workspace's content."""

from typing import Any

from marvin.repos.seed.bundle_columns import import_columns, parse_datetime


class ContentRestore:
    """Collections, entry types, entries, resources and tags, with what joins them."""

    def _create_collection(self, data: dict[str, Any]) -> None:
        """Create a collection if it doesn't exist, or update it when overwrite is enabled.

        Args:
            data: Collection data from seed file
        """
        # Marvin's workflow collections (inbox/drafts/needs-review/approved/archive) are seeded per
        # workspace and locked from create/edit — trying to recreate or overwrite them on restore
        # fails with a 403. They are status-driven, so entries land in them by status regardless;
        # skip them entirely.
        from marvin.services.collections.system_collections import SYSTEM_COLLECTION_SLUGS

        if data["slug"] in SYSTEM_COLLECTION_SLUGS:
            self.logger.debug(f"Skipping system collection (Marvin-managed, auto-seeded): {data['slug']}")
            return

        existing = self.repos.collections.multi_query({"slug": data["slug"]})

        create_data = {
            "name": data["name"],
            "slug": data["slug"],
            "description": data.get("description"),
            "sort_order": data.get("sortOrder", 0),
            "icon": data.get("icon"),
            "color": data.get("color"),
            "metadata_json": data.get("metadataJson"),
            **import_columns(data, "collections"),
        }

        if existing:
            if self._overwrite:
                self.repos.collections.update(existing[0].id, create_data)
                self.logger.info(f"Overwrote collection: {data['slug']}")
            else:
                self.logger.debug(f"Collection already exists: {data['slug']}")
            return

        self.repos.collections.create(create_data)
        self.logger.info(f"Created collection: {data['slug']}")

    def _create_entry_type(self, data: dict[str, Any]) -> None:
        """Create an entry type if it doesn't exist, or update it when overwrite is enabled.

        Args:
            data: Entry type data from seed file
        """
        # Check both slug AND group_id to respect UNIQUE (group_id, slug) constraint
        existing = self.repos.entry_types.multi_query({"slug": data["slug"], "group_id": self.repos.group_id})

        create_data = {
            "name": data["name"],
            "slug": data["slug"],
            "icon": data.get("icon"),
            "color": data.get("color"),
            "description": data.get("description"),
            "sort_order": data.get("sortOrder", 0),
            "content_schema": data.get("schemaJson", {}),
        }
        create_data.update({k: v for k, v in import_columns(data, "entry_types").items() if v is not None})
        # Only when the file carries it: an older export without the key must not clear a pattern on overwrite.
        if "pageUrlPattern" in data:
            create_data["page_url_pattern"] = data["pageUrlPattern"]

        if existing:
            if self._overwrite:
                self.repos.entry_types.update(existing[0].id, create_data)
                self.logger.info(f"Overwrote entry type: {data['slug']}")
            else:
                self.logger.debug(f"Entry type already exists in workspace: {data['slug']}")
            return

        self.repos.entry_types.create(create_data)
        self.logger.info(f"Created entry type: {data['slug']}")

    def _create_entry(self, data: dict[str, Any]) -> None:
        """Create an entry with collection assignments, or update it when overwrite is enabled.

        Args:
            data: Entry data from seed file
        """
        existing_list = self.repos.entries.multi_query({"slug": data["slug"]})

        # Get entry type - handle explicit scope or auto-prefer workspace over system
        entry_type_slug = data["entryType"]
        entry_type_scope = data.get("entryTypeScope")  # Optional: "system", "workspace", or None

        if entry_type_scope == "system":
            entry_types = self.repos.entry_types.multi_query({"slug": entry_type_slug, "group_id": None})
        elif entry_type_scope == "workspace":
            entry_types = self.repos.entry_types.multi_query({"slug": entry_type_slug, "group_id": self.repos.group_id})
        else:
            # Auto-prefer: workspace type first, then system type
            entry_types = self.repos.entry_types.multi_query({"slug": entry_type_slug, "group_id": self.repos.group_id})
            if not entry_types:
                entry_types = self.repos.entry_types.multi_query({"slug": entry_type_slug})

        if not entry_types:
            scope_msg = f" (scope: {entry_type_scope})" if entry_type_scope else ""
            raise ValueError(f"Entry type not found: {entry_type_slug}{scope_msg}")

        entry_type = entry_types[0]
        dates = {"publish_at": parse_datetime(data.get("publishAt")), "expire_at": parse_datetime(data.get("expireAt"))}
        # Without it the repository stamps "now" on a published entry, re-dating the site.
        if data.get("publishedAt"):
            dates["published_at"] = parse_datetime(data["publishedAt"])

        if existing_list:
            if not self._overwrite:
                self.logger.debug(f"Entry already exists: {data['slug']}")
                return

            existing = existing_list[0]

            # Update content fields only — do not change entry_type_id
            update_data = {
                "title": data["title"],
                "slug": data["slug"],
                "status": data.get("status", "draft"),
                "summary": data.get("summary"),
                "description": data.get("description"),
                "data_json": data.get("data", {}),
                "metadata_json": data.get("metadataJson"),
                **dates,
            }
            self.repos.entries.update(existing.id, update_data)
            self.logger.info(f"Overwrote entry: {data['slug']}")

            # Clear junction rows and rebuild from bundle
            from marvin.db.models.platform import EntryAssets, EntryCollections, EntryResources, EntryTags

            self.repos.session.query(EntryCollections).filter(EntryCollections.entry_id == existing.id).delete()
            self.repos.session.query(EntryResources).filter(EntryResources.entry_id == existing.id).delete()
            self.repos.session.query(EntryAssets).filter(EntryAssets.entry_id == existing.id).delete()
            self.repos.session.query(EntryTags).filter(EntryTags.entry_id == existing.id).delete()
            self.repos.session.commit()

            entry_id = existing.id
        else:
            create_data = {
                "entry_type_id": entry_type.id,
                "title": data["title"],
                "slug": data["slug"],
                "status": data.get("status", "draft"),
                "summary": data.get("summary"),
                "description": data.get("description"),
                "data_json": data.get("data", {}),
                "metadata_json": data.get("metadataJson"),
                **dates,
            }

            entry = self.repos.entries.create(create_data)
            self.logger.info(f"Created entry: {data['slug']} (type: {entry_type_slug})")
            entry_id = entry.id

        # Handle collection assignments
        collection_assignments = data.get("collections", [])
        if collection_assignments:
            self._assign_to_collections(entry_id, collection_assignments)

        # Handle resource assignments
        resource_assignments = data.get("resources", [])
        if resource_assignments:
            self._assign_to_resources(entry_id, resource_assignments)

        # Handle asset assignments
        asset_assignments = data.get("assets", [])
        if asset_assignments:
            self._assign_to_assets(entry_id, asset_assignments)

        # Handle tag membership (slug list) — resolve/create each tag and link it.
        tag_slugs = data.get("tags", [])
        if tag_slugs:
            self._assign_to_tags(entry_id, tag_slugs)

    def _get_seed_user_id(self) -> str | None:
        """Get a user ID for seed-created records.

        Returns the first admin user's ID, or the first user if no admin exists.
        """
        if hasattr(self, "_seed_user_id"):
            return self._seed_user_id

        from marvin.db.models.users import Users

        admin = self.repos.session.query(Users).filter(Users.admin == True).first()  # noqa: E712
        if admin:
            self._seed_user_id = admin.id
            return self._seed_user_id

        user = self.repos.session.query(Users).first()
        self._seed_user_id = user.id if user else None
        return self._seed_user_id

    def _create_resource(self, data: dict[str, Any]) -> None:
        """Create a resource if it doesn't exist, or update it when overwrite is enabled.

        Args:
            data: Resource data from seed file
        """
        existing = self.repos.resources.multi_query({"slug": data["slug"]})

        user_id = self._get_seed_user_id()
        if not user_id:
            self.logger.warning(f"No user found for resource creation, skipping: {data['slug']}")
            return

        create_data = {
            "group_id": self.repos.group_id,
            "name": data["name"],
            "slug": data["slug"],
            "resource_type": data.get("resourceType", "material"),
            "description": data.get("description"),
            "url": data.get("url"),
            "external_id": data.get("externalId"),
            "metadata_json": data.get("metadataJson"),
            "created_by": user_id,
            **import_columns(data, "resources"),
        }

        from marvin.db.models.platform import ResourceTags

        tag_slugs = data.get("tags", [])

        if existing:
            if self._overwrite:
                self.repos.resources.update(existing[0].id, create_data)
                self.logger.info(f"Overwrote resource: {data['slug']}")
                self.repos.session.query(ResourceTags).filter(ResourceTags.resource_id == existing[0].id).delete()
                self.repos.session.commit()
                if tag_slugs:
                    self._link_tags(ResourceTags, "resource_id", existing[0].id, tag_slugs)
            else:
                self.logger.debug(f"Resource already exists: {data['slug']}")
            return

        resource = self.repos.resources.create(create_data)
        self.logger.info(f"Created resource: {data['slug']}")
        if tag_slugs:
            self._link_tags(ResourceTags, "resource_id", resource.id, tag_slugs)

    def _assign_to_resources(self, entry_id: str, assignments: list[dict[str, Any]]) -> None:
        """Link an entry to resources with role and position.

        Args:
            entry_id: UUID of the entry
            assignments: List of {slug: str, role?: str, position?: int} dicts
        """
        for assignment in assignments:
            resource_slug = assignment["slug"]
            role = assignment.get("role")
            position = assignment.get("position", 0)

            resources = self.repos.resources.multi_query({"slug": resource_slug})
            if not resources:
                self.logger.warning(f"Resource not found: {resource_slug}")
                continue

            resource = resources[0]

            try:
                from marvin.db.models.platform import EntryResources

                junction = EntryResources(
                    entry_id=entry_id,
                    resource_id=resource.id,
                    role=role,
                    position=position,
                    metadata_json=assignment.get("metadataJson"),
                )
                self.repos.session.add(junction)
                self.repos.session.commit()
                self.logger.debug(f"Linked resource: {resource_slug} (role: {role})")
            except Exception as e:
                self.repos.session.rollback()
                self.logger.error(f"Failed to link resource {resource_slug}: {e}")
                self._record("entry_resource_links", resource_slug, e)

    def _create_tag(self, data: dict[str, Any]) -> None:
        """Create (or find) a tag from the exported vocabulary. Idempotent by slug.

        Args:
            data: {slug, name, color?} dict from the seed file
        """
        from marvin.schemas.platform import TagCreate

        name = data.get("name") or data.get("slug")
        # TagsRepository.create is find-or-create by slug, so re-import doesn't duplicate.
        self.repos.tags.create(TagCreate(name=name, slug=data.get("slug"), color=data.get("color")))

    def _link_tags(self, junction_cls, fk_field: str, entity_id: str, tag_slugs: list[str]) -> None:
        """Link an entity to tags by slug through its junction table, creating missing tags.

        Shared by entries/assets/resources — pass the junction model (EntryTags/AssetTags/
        ResourceTags) and its owning FK column name ("entry_id"/"asset_id"/"resource_id").
        """
        for slug in tag_slugs:
            tag = self.repos.tags.find_or_create(slug)
            if tag is None:
                continue
            try:
                exists = (
                    self.repos.session.query(junction_cls).filter(getattr(junction_cls, fk_field) == entity_id, junction_cls.tag_id == tag.id).first()
                )
                if exists is None:
                    self.repos.session.add(junction_cls(**{fk_field: entity_id, "tag_id": tag.id}))
                    self.repos.session.commit()
                    self.logger.debug(f"Tagged {fk_field}={entity_id} with: {slug}")
            except Exception as e:
                self.repos.session.rollback()
                self.logger.error(f"Failed to tag {fk_field}={entity_id} with {slug}: {e}")
                self._record("tag_links", slug, e)

    def _assign_to_tags(self, entry_id: str, tag_slugs: list[str]) -> None:
        """Link an entry to tags by slug, creating any missing tag on the fly."""
        from marvin.db.models.platform import EntryTags

        self._link_tags(EntryTags, "entry_id", entry_id, tag_slugs)

    def _assign_to_collections(self, entry_id: str, assignments: list[dict[str, Any]]) -> None:
        """Assign an entry to collections with order.

        Args:
            entry_id: UUID of the entry
            assignments: List of {slug: str, order: int} dicts
        """
        for assignment in assignments:
            collection_slug = assignment["slug"]
            order = assignment.get("order", 0)

            # Look up collection
            collections = self.repos.collections.multi_query({"slug": collection_slug})
            if not collections:
                self.logger.warning(f"Collection not found: {collection_slug}")
                continue

            collection = collections[0]

            # Create junction record
            try:
                # Use the EntryCollections model directly
                from marvin.db.models.platform import EntryCollections

                junction = EntryCollections(
                    entry_id=entry_id,
                    collection_id=collection.id,
                    sort_order=order,
                    role=assignment.get("role"),
                    metadata_json=assignment.get("metadataJson"),
                )
                self.repos.session.add(junction)
                self.repos.session.commit()
                self.logger.debug(f"Added to collection: {collection_slug} (order: {order})")
            except Exception as e:
                self.repos.session.rollback()
                self.logger.error(f"Failed to add to collection {collection_slug}: {e}")
                self._record("entry_collection_links", collection_slug, e)

    def _assign_to_assets(self, entry_id: str, assignments: list[dict[str, Any]]) -> None:
        """Link an entry to assets with role and position.

        Args:
            entry_id: UUID of the entry
            assignments: List of {slug: str, role?: str, position?: int, metadataJson?: dict} dicts
        """
        for assignment in assignments:
            asset_slug = assignment["slug"]

            assets = self.repos.assets.multi_query({"slug": asset_slug})
            if not assets:
                self.logger.warning(f"Asset not found: {asset_slug}")
                continue

            try:
                from marvin.db.models.platform import EntryAssets

                junction = EntryAssets(
                    entry_id=entry_id,
                    asset_id=assets[0].id,
                    position=assignment.get("position", 0),
                    role=assignment.get("role"),
                    metadata_json=assignment.get("metadataJson"),
                )
                self.repos.session.add(junction)
                self.repos.session.commit()
                self.logger.debug(f"Linked asset: {asset_slug}")
            except Exception as e:
                self.repos.session.rollback()
                self.logger.error(f"Failed to link asset {asset_slug}: {e}")
                self._record("entry_asset_links", asset_slug, e)
