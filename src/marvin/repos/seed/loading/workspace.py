"""Restores the workspace itself: metadata, site preferences, settings and variables."""

from typing import TYPE_CHECKING, Any

from marvin.repos.seed.bundle_columns import import_columns

if TYPE_CHECKING:
    from marvin.schemas.group.group import GroupRead


class WorkspaceRestore:
    """The workspace row, its site preferences and settings, and its variables."""

    def _ensure_workspace(self, data: dict[str, Any]) -> "GroupRead":
        """Create workspace if it doesn't exist, or return existing one.

        Args:
            data: Workspace data from seed file

        Returns:
            GroupRead: The workspace/group
        """
        from marvin.schemas.group.group import GroupCreate
        from marvin.services.group.group_service import create_group

        # Check if workspace exists by slug (if provided) or by name
        existing_groups = None

        if data.get("slug"):
            # Try to find by slug first
            existing_groups = self.repos.groups.multi_query({"slug": data["slug"]})
            if existing_groups:
                self.logger.info(f"Workspace found by slug: {data['slug']}")
                return existing_groups[0]

        # If no slug or slug not found, try to find by name
        existing_groups = self.repos.groups.multi_query({"name": data["name"]})
        if existing_groups:
            self.logger.info(f"Workspace found by name: {data['name']}")
            return existing_groups[0]

        # Create new workspace if not found
        group_create = GroupCreate(
            name=data["name"],
            slug=data.get("slug"),  # Optional, will be auto-generated if not provided
        )

        workspace = create_group(self.repos, group_create)
        self.logger.info(f"Created workspace: {workspace.name} ({workspace.slug})")
        return workspace

    def _update_site_preferences(self, data: dict[str, Any]) -> None:
        """Update site preferences for the workspace.

        Args:
            data: Site configuration data from seed file
        """
        # Map camelCase JSON fields to snake_case database fields
        update_data = {
            "site_title": data.get("title"),
            "site_tagline": data.get("tagline"),
            "site_description": data.get("description"),
            "site_canonical_url": data.get("canonicalUrl"),
            "site_logo": data.get("logo"),
            "site_favicon": data.get("favicon"),
            "site_locale": data.get("locale"),
            "site_timezone": data.get("timezone"),
            "site_contact_email": data.get("contactEmail"),
            **({"site_auto_rebuild": bool(data["autoRebuild"])} if "autoRebuild" in data else {}),
            **(
                {"scheduled_publish_requires_approval": bool(data["scheduledPublishRequiresApproval"])}
                if "scheduledPublishRequiresApproval" in data
                else {}
            ),
            "site_social_json": data.get("social"),
            "site_metadata_json": data.get("metadataJson"),
        }

        # Remove None values to avoid overwriting existing data with nulls
        update_data = {k: v for k, v in update_data.items() if v is not None}

        if update_data:
            # Update preferences using the preferences repository
            # Use multi_query to find by group_id, then update by group_id (not id)
            prefs_list = self.repos.group_preferences.multi_query({"group_id": self.repos.group_id})
            if prefs_list:
                # Update using group_id as the match key
                self.repos.group_preferences.update(self.repos.group_id, update_data, match_key="group_id")
                self.logger.info(f"Updated site preferences ({len(update_data)} fields)")
            else:
                self.logger.warning("Group preferences not found - cannot update site settings")

        self._restore_settings(import_columns(data, "site"))

    def _restore_settings(self, values: dict[str, Any]) -> None:
        """Workspace settings beyond the site's own. A setting already changed here is replaced only with overwrite."""
        from marvin.db.models.groups.preferences import GroupPreferencesModel

        prefs = self.repos.session.query(GroupPreferencesModel).filter_by(group_id=self.repos.group_id).first()
        if prefs is None:
            return
        for column, value in values.items():
            default = GroupPreferencesModel.__table__.c[column].default
            untouched = getattr(prefs, column) in (None, default.arg if default is not None else None)
            if value is not None and (self._overwrite or untouched):
                setattr(prefs, column, value)
        self.repos.session.commit()

    def _import_variables(self, variables_data: list[dict[str, Any]]) -> int:
        """Create/update workspace variables (plaintext) by slug. Idempotent unless overwrite."""
        from marvin.db.models.groups.variables import WorkspaceVariable

        count = 0
        for v in variables_data:
            slug = v.get("slug")
            if not slug:
                continue
            existing = self.repos.session.query(WorkspaceVariable).filter_by(group_id=self.repos.group_id, slug=slug).first()
            try:
                if existing:
                    if not self._overwrite:
                        self.logger.debug(f"Variable already exists: {slug}")
                        continue
                    existing.name = v.get("name", slug)
                    existing.description = v.get("description")
                    existing.value = v.get("value", existing.value)
                else:
                    self.repos.session.add(
                        WorkspaceVariable(
                            session=self.repos.session,
                            group_id=self.repos.group_id,
                            name=v.get("name", slug),
                            slug=slug,
                            description=v.get("description"),
                            value=v.get("value", ""),
                        )
                    )
                self.repos.session.commit()
                count += 1
                self.logger.info(f"Imported variable: {slug}")
            except Exception as e:
                self.repos.session.rollback()
                self.logger.error(f"Failed to import variable {slug}: {e}")
                self._record("variables", slug, e)
        return count
