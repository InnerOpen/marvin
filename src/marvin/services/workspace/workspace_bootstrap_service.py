"""
Service for bootstrapping new workspaces with default content.
"""

import json

from pydantic import UUID4

from marvin.db.models.groups import Groups
from marvin.db.models.users.roles import PlatformRole, WorkspaceRole
from marvin.repos.repository_factory import AllRepositories
from marvin.repos.seed.resources.system_entry_types import system_entry_types
from marvin.schemas.platform import EntryTypeCreate


class WorkspaceBootstrapService:
    """
    Static service for bootstrapping newly created workspaces.

    Creates default entry types, collections, and workspace memberships
    to make a workspace immediately usable.
    """

    # The entry types each new workspace gets its own copy of. Their definition is the system entry types file;
    # WORKSPACE_EXTRA_FIELDS is all a workspace's copy adds to it.
    DEFAULT_ENTRY_TYPE_SLUGS = ("page", "article", "project", "reference", "navigation-item", "resource", "faq")
    WORKSPACE_EXTRA_FIELDS = {
        "article": [{"key": "heroImage", "label": "Hero Image", "type": "asset", "role": "hero", "required": False}],
        "project": [
            {"key": "gallery", "label": "Gallery", "type": "asset-list"},
            {"key": "relatedResources", "label": "Related Resources", "type": "resource-list"},
        ],
        "reference": [{"key": "relatedEntries", "label": "Related Entries", "type": "resource-list"}],
        "resource": [{"key": "assets", "label": "Assets", "type": "asset-list"}],
    }

    @classmethod
    def default_entry_types(cls) -> list[dict]:
        """Column values for a new workspace's copies, read from the same file the system types are seeded from."""
        columns = {"content_schema": "schema_json", "rendering": "rendering_json", "capabilities": "capabilities_json", "recipe": "recipe_json"}
        by_slug = {d["slug"]: d for d in json.loads(system_entry_types.read_text(encoding="utf-8"))}
        out = []
        for slug in cls.DEFAULT_ENTRY_TYPE_SLUGS:
            parsed = EntryTypeCreate(**by_slug[slug]).model_dump(exclude_unset=True)
            data = {columns.get(key, key): value for key, value in parsed.items()}
            if extra := cls.WORKSPACE_EXTRA_FIELDS.get(slug):
                data["schema_json"] = {**data["schema_json"], "fields": [*data["schema_json"]["fields"], *extra]}
            out.append(data)
        return out

    DEFAULT_COLLECTIONS = [
        {
            "slug": "featured",
            "name": "Featured",
            "description": "Featured content",
            "sort_order": 1,
        },
    ]

    @staticmethod
    def bootstrap(repos: AllRepositories, workspace: Groups, creator_id: UUID4) -> None:
        """
        Bootstrap a newly created workspace with default content.

        Creates:
        1. Default entry types (page, post, project)
        2. Default collections (featured)
        3. Workspace memberships (creator as OWNER, all admins as ADMIN)

        Args:
            repos: Repository factory for database access
            workspace: The newly created workspace
            creator_id: The user ID of the workspace creator
        """
        # 1. Create default entry types
        from marvin.db.models.platform.entry_types import EntryTypes

        for entry_type_data in WorkspaceBootstrapService.default_entry_types():
            entry_type = EntryTypes(
                session=repos.session,
                group_id=workspace.id,
                **entry_type_data,
            )
            repos.session.add(entry_type)

        # 2. Create default collections
        from marvin.db.models.platform.collections import Collections

        for collection_data in WorkspaceBootstrapService.DEFAULT_COLLECTIONS:
            collection = Collections(
                session=repos.session,
                group_id=workspace.id,
                **collection_data,
            )
            repos.session.add(collection)

        # System workflow collections (Inbox/Drafts/Needs Review/Approved) — smart, locked,
        # internal. Idempotent; membership materializes as entries are created.
        from marvin.services.collections.system_collections import seed_system_workflow_collections

        seed_system_workflow_collections(repos.session, workspace.id)

        # 3. Add creator as OWNER
        repos.workspace_members.add_member(
            user_id=creator_id,
            workspace_id=workspace.id,
            role=WorkspaceRole.OWNER,
        )

        # 4. Add all SUPER_ADMIN users as ADMIN (for convenience)
        from sqlalchemy import select

        from marvin.db.models.users.users import Users

        stmt = select(Users).where(Users.platform_role == PlatformRole.SUPER_ADMIN)
        super_admins = repos.session.execute(stmt).scalars().all()

        for admin_user in super_admins:
            # Skip if this is the creator (already added as OWNER)
            if admin_user.id == creator_id:
                continue

            try:
                repos.workspace_members.add_member(
                    user_id=admin_user.id,
                    workspace_id=workspace.id,
                    role=WorkspaceRole.ADMIN,
                )
            except Exception:
                # Skip if already a member (shouldn't happen, but be defensive)
                repos.session.rollback()
                continue

        # Flush changes but don't commit (caller will commit)
        repos.session.flush()
