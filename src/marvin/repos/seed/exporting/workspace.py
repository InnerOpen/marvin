"""Exports the workspace itself: metadata, site preferences and variables."""

from typing import Any

from marvin.repos.seed.bundle_columns import export_columns


class WorkspaceExport:
    """The workspace row, its site preferences and its variables."""

    def _export_workspace_metadata(self) -> dict[str, Any]:
        """Export workspace metadata.

        Returns:
            Dictionary with workspace name and owner emails
        """
        workspace = self.repos.groups.get_one(self.repos.group_id)

        if not workspace:
            return {}

        # Get all workspace members with OWNER role
        from marvin.db.models.users.workspace_members import WorkspaceMembers

        owner_members = (
            self.repos.session.query(WorkspaceMembers)
            .filter(
                WorkspaceMembers.group_id == self.repos.group_id,
                WorkspaceMembers.workspace_role == "OWNER",
            )
            .all()
        )

        # Get owner emails
        owner_emails = []
        for member in owner_members:
            user = self.repos.users.get_one(member.user_id)
            if user and user.email:
                owner_emails.append(user.email)

        result: dict[str, Any] = {
            "name": workspace.name,
            # Note: slug NOT exported to prevent conflicts on re-import
            # The workspace will be matched by name, keeping its existing slug
        }

        # Only add ownerEmails if there are any
        if owner_emails:
            result["ownerEmails"] = owner_emails

        return result

    def _export_site_preferences(self) -> dict[str, Any]:
        """Export site preferences/configuration.

        Returns:
            Dictionary with site configuration fields
        """
        prefs_list = self.repos.group_preferences.multi_query({"group_id": self.repos.group_id})

        if not prefs_list:
            return {}

        prefs = prefs_list[0]
        from marvin.db.models.groups.preferences import GroupPreferencesModel

        row = self.repos.session.query(GroupPreferencesModel).filter_by(group_id=self.repos.group_id).first()

        return {
            **export_columns(row, "site"),
            "title": prefs.site_title,
            "tagline": prefs.site_tagline,
            "description": prefs.site_description,
            "canonicalUrl": prefs.site_canonical_url,
            "logo": prefs.site_logo,
            "favicon": prefs.site_favicon,
            "locale": prefs.site_locale,
            "timezone": prefs.site_timezone,
            "contactEmail": prefs.site_contact_email,
            "autoRebuild": prefs.site_auto_rebuild,
            "scheduledPublishRequiresApproval": prefs.scheduled_publish_requires_approval,
            "social": prefs.site_social_json,
            "metadataJson": prefs.site_metadata_json,
        }

    def _export_variables(self) -> list[dict[str, Any]]:
        """Export workspace variables (plaintext by design — safe to carry in the bundle)."""
        from marvin.db.models.groups.variables import WorkspaceVariable

        rows = (
            self.repos.session.query(WorkspaceVariable)
            .filter(WorkspaceVariable.group_id == self.repos.group_id)
            .order_by(WorkspaceVariable.slug)
            .all()
        )
        return [{"name": v.name, "slug": v.slug, "description": v.description, "value": v.value} for v in rows]
