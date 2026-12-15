"""Complete workspace seed loader for importing workspace data from JSON."""

import json
import zipfile
from pathlib import Path
from typing import Any

from marvin.core.root_logger import get_logger
from marvin.repos.repository_factory import AllRepositories
from marvin.repos.seed.loading.ai import AIRestore
from marvin.repos.seed.loading.assets import AssetRestore
from marvin.repos.seed.loading.automation import AutomationRestore
from marvin.repos.seed.loading.connections import ConnectionRestore
from marvin.repos.seed.loading.content import ContentRestore
from marvin.repos.seed.loading.emails import EmailRestore
from marvin.repos.seed.loading.rows import RowRestore
from marvin.repos.seed.loading.secrets import SecretRestore
from marvin.repos.seed.loading.workspace import WorkspaceRestore


class WorkspaceSeedLoader(
    WorkspaceRestore,
    AssetRestore,
    ContentRestore,
    AIRestore,
    SecretRestore,
    ConnectionRestore,
    AutomationRestore,
    EmailRestore,
    RowRestore,
):
    """Loads complete workspace data from seed files.

    Supports the full workspace seed format including:
    - workspace metadata
    - site configuration
    - collections
    - entry_types
    - entries (with collection assignments)
    - resources
    - assets
    """

    def __init__(self, repos: AllRepositories, logger=None):
        """Initialize loader with repository access.

        Args:
            repos: Repository factory for database operations
            logger: Optional logger instance
        """
        self.repos = repos
        self.logger = logger or get_logger(__name__)
        self._failed: list[dict[str, str | None]] = []  # what did not come back from the load in progress: {kind, item, problem}
        self._seed_user_id: str | None  # lazily cached by _get_seed_user_id (guarded by hasattr)

    @property
    def failed(self) -> list[dict[str, str | None]]:
        """What the last load did not restore, one {kind, item, problem} per row, secret or setting (its length is the result's `errors`)."""
        return list(self._failed)

    def load_seed_file(
        self, seed_file: Path, overwrite: bool = False, target_group_id: str | None = None, backup_key: str | None = None
    ) -> dict[str, int]:
        """Load a complete workspace seed from a JSON file.

        Args:
            seed_file: Path to workspace seed JSON file
            overwrite: When True, existing records matched by slug are updated
            target_group_id: When set, import into this workspace instead of reading from JSON.
                             Used for owner-scoped imports to prevent cross-workspace access.
            backup_key: Per-workspace backup key used to decrypt secret values. When omitted,
                        the target workspace's stored key is tried, else secrets import valueless.

        Returns:
            Dictionary with counts by type
        """
        self.logger.info(f"Loading workspace seed from: {seed_file}")

        with open(seed_file) as f:
            data = json.load(f)

        return self._load_data(data, zip_file=None, overwrite=overwrite, target_group_id=target_group_id, backup_key=backup_key)

    def load_seed_zip(
        self, zip_path: Path, overwrite: bool = False, target_group_id: str | None = None, backup_key: str | None = None
    ) -> dict[str, int]:
        """Load a workspace seed bundle from a zip file (JSON + asset binaries).

        Args:
            zip_path: Path to workspace bundle zip file
            overwrite: When True, existing records matched by slug are updated
            target_group_id: When set, import into this workspace instead of reading from JSON.
                             Used for owner-scoped imports to prevent cross-workspace access.
            backup_key: Per-workspace backup key used to decrypt secret values. When omitted,
                        the target workspace's stored key is tried, else secrets import valueless.

        Returns:
            Dictionary with counts by type
        """
        self.logger.info(f"Loading workspace bundle from: {zip_path}")

        with zipfile.ZipFile(zip_path, "r") as zf:
            # Find the root-level JSON file (name varies by export date/slug)
            json_name = next(
                (n for n in zf.namelist() if n.endswith(".json") and "/" not in n),
                "workspace-export.json",  # fallback for older bundles
            )
            with zf.open(json_name) as f:
                data = json.load(f)

            return self._load_data(data, zip_file=zf, overwrite=overwrite, target_group_id=target_group_id, backup_key=backup_key)

    def _load_data(  # noqa: C901 — orchestrates the full seed load; splitting would spread tightly-coupled steps
        self,
        data: dict[str, Any],
        zip_file: zipfile.ZipFile | None = None,
        overwrite: bool = False,
        target_group_id: str | None = None,
        backup_key: str | None = None,
    ) -> dict[str, int]:
        """Load workspace data from a parsed dict, optionally extracting asset binaries from a zip.

        Args:
            data: Parsed workspace seed dict
            zip_file: Open ZipFile for binary extraction, or None for metadata-only
            overwrite: When True, existing records matched by slug are updated
            target_group_id: When set, bypass workspace resolution from JSON and import
                             directly into this workspace (owner-scoped import path).
            backup_key: Per-workspace backup key used to decrypt secret values.

        Returns:
            Dictionary with counts by type
        """
        self._overwrite = overwrite
        self._backup_key = backup_key
        self._failed = []
        results = {
            "collections": 0,
            "tags": 0,
            "entry_types": 0,
            "entries": 0,
            "resources": 0,
            "assets": 0,
            "variables": 0,
            "secrets": 0,
            "ai_settings": 0,
            "integrations": 0,
            "ai_providers": 0,
            "mcp_servers": 0,
            "smtp_profiles": 0,
            "webhooks": 0,
            "agents": 0,
            "incoming_webhooks": 0,
            "automations": 0,
            "scheduled_tasks": 0,
            "forms": 0,
            "email_templates": 0,
            "email_subscriptions": 0,
            "integration_subscriptions": 0,
            "notifications": 0,
            "packages": 0,
            "errors": 0,
        }

        # 0. Resolve workspace: use caller-supplied ID (owner path) or read from JSON (admin path)
        workspace_data = data.get("workspace")
        workspace = None
        if target_group_id:
            from marvin.repos.all_repositories import get_repositories

            self.repos = get_repositories(self.repos.session, group_id=target_group_id)
            workspace = self.repos.groups.get_one(target_group_id)
            self.logger.info(f"Importing into caller's workspace: {workspace.name if workspace else target_group_id}")

            site_data = data.get("site")
            if site_data:
                self._update_site_preferences(site_data)
        elif workspace_data:
            workspace = self._ensure_workspace(workspace_data)
            from marvin.repos.all_repositories import get_repositories

            self.repos = get_repositories(self.repos.session, group_id=workspace.id)
            self.logger.info(f"Using workspace: {workspace.name} ({workspace.slug})")

            site_data = data.get("site")
            if site_data:
                self._update_site_preferences(site_data)

        # 1. Collections
        collections_data = data.get("collections", [])
        if collections_data:
            self.logger.info(f"Creating {len(collections_data)} collections...")
            for coll_data in collections_data:
                try:
                    self._create_collection(coll_data)
                    results["collections"] += 1
                except Exception as e:
                    self.repos.session.rollback()
                    self.logger.error(f"Failed to create collection {coll_data.get('slug')}: {e}")
                    self._record("collections", coll_data.get("slug"), e)

        # 1.5 Tags — recreate the vocabulary (slug + name + color) before entries so entry tag
        # links resolve. Find-or-create by slug, so re-importing is idempotent.
        tags_data = data.get("tags", [])
        if tags_data:
            self.logger.info(f"Creating {len(tags_data)} tags...")
            for tag_data in tags_data:
                try:
                    self._create_tag(tag_data)
                    results["tags"] += 1
                except Exception as e:
                    self.repos.session.rollback()
                    self.logger.error(f"Failed to create tag {tag_data.get('slug')}: {e}")
                    self._record("tags", tag_data.get("slug"), e)

        # 2. Entry Types
        entry_types_data = data.get("entry_types", [])
        if entry_types_data:
            self.logger.info(f"Creating {len(entry_types_data)} entry types...")
            for et_data in entry_types_data:
                try:
                    self._create_entry_type(et_data)
                    results["entry_types"] += 1
                except Exception as e:
                    self.repos.session.rollback()
                    self.logger.error(f"Failed to create entry type {et_data.get('slug')}: {e}")
                    self._record("entry_types", et_data.get("slug"), e)

        # 3. Resources (before entries so entry-resource links can resolve)
        resources_data = data.get("resources", [])
        if resources_data:
            self.logger.info(f"Creating {len(resources_data)} resources...")
            for res_data in resources_data:
                try:
                    self._create_resource(res_data)
                    results["resources"] += 1
                except Exception as e:
                    self.repos.session.rollback()
                    self.logger.error(f"Failed to create resource {res_data.get('slug')}: {e}")
                    self._record("resources", res_data.get("slug"), e)

        # 4. Assets (before entries so entry-asset links can resolve)
        assets_data = data.get("assets", [])
        if assets_data:
            self.logger.info(f"Importing {len(assets_data)} assets...")
            results["assets"] = self._import_assets(assets_data, zip_file)

        # 5. Entries
        entries_data = data.get("entries", [])
        if entries_data:
            self.logger.info(f"Creating {len(entries_data)} entries...")
            for entry_data in entries_data:
                try:
                    self._create_entry(entry_data)
                    results["entries"] += 1
                except Exception as e:
                    self.repos.session.rollback()
                    self.logger.error(f"Failed to create entry {entry_data.get('slug')}: {e}")
                    self._record("entries", entry_data.get("slug"), e)

        # 6. Workspace settings: variables, AI policy, secrets. Scoped to the resolved workspace, so
        # they are skipped on a metadata-only load that never bound a group_id.
        if self.repos.group_id:
            variables_data = data.get("variables", [])
            if variables_data:
                self.logger.info(f"Importing {len(variables_data)} variables...")
                results["variables"] = self._import_variables(variables_data)

            ai_data = data.get("ai_settings")
            if ai_data and self._import_ai_settings(ai_data):
                results["ai_settings"] = 1

            secrets_data = data.get("secrets", [])
            if secrets_data:
                self.logger.info(f"Importing {len(secrets_data)} secrets...")
                results["secrets"] = self._import_secrets(secrets_data)

            # 7. Connections & config. Dependency order: providers→models, integrations→subscriptions,
            # templates→subscriptions. Credentials are referenced by secret_ref (restored in secrets).
            results["ai_providers"] = self._import_ai_providers(data.get("ai_providers", []))
            results["integrations"] = self._import_integrations(data.get("integrations", []))
            results["mcp_servers"] = self._import_mcp_servers(data.get("mcp_servers", []))
            results["smtp_profiles"] = self._import_smtp_profiles(data.get("smtp_profiles", []))
            results["webhooks"] = self._import_webhooks(data.get("webhooks", []))
            results["agents"] = self._import_agents(data.get("agents", []))
            results["incoming_webhooks"] = self._import_incoming_webhooks(data.get("incoming_webhooks", []))
            results["email_templates"] = self._import_email_templates(data.get("email_templates", []))
            results["email_subscriptions"] = self._import_email_subscriptions(data.get("email_subscriptions", []))
            results["integration_subscriptions"] = self._import_integration_subscriptions(data.get("integration_subscriptions", []))
            results["notifications"] = self._import_notifications(data.get("notifications"))
            results["automations"] = self._import_automations(data.get("automations", []))
            results["scheduled_tasks"] = self._import_scheduled_tasks(data.get("scheduled_tasks", []))
            results["forms"] = self._import_forms(data.get("forms", []))
            results["packages"] = self._import_packages(data.get("packages", []))

        results["errors"] = len(self._failed)
        self.logger.info(
            f"Seed loaded: {results['collections']} collections, "
            f"{results['tags']} tags, "
            f"{results['entry_types']} entry types, "
            f"{results['entries']} entries, "
            f"{results['resources']} resources, "
            f"{results['assets']} assets, "
            f"{results['variables']} variables, "
            f"{results['secrets']} secrets, "
            f"{results['ai_settings']} AI settings, "
            f"{results['errors']} errors"
        )
        self.logger.info(
            f"Connections loaded: {results['integrations']} integrations, {results['ai_providers']} AI providers, "
            f"{results['mcp_servers']} MCP servers, {results['smtp_profiles']} SMTP profiles, {results['webhooks']} webhooks, "
            f"{results['incoming_webhooks']} incoming webhooks, {results['automations']} automations, "
            f"{results['scheduled_tasks']} scheduled tasks, {results['forms']} forms, {results['email_templates']} email templates, "
            f"{results['email_subscriptions']} email subs, {results['integration_subscriptions']} integration subs"
        )

        # 6. Send owner invitation emails if provided (admin path only — owner already has access)
        if workspace_data and workspace and not target_group_id:
            owner_emails = []
            if workspace_data.get("ownerEmail"):
                owner_emails.append(workspace_data["ownerEmail"])
            if workspace_data.get("ownerEmails"):
                owner_emails.extend(workspace_data["ownerEmails"])

            for owner_email in owner_emails:
                try:
                    self._send_owner_invitation(owner_email, workspace)
                except Exception as e:
                    self.logger.error(f"Failed to send owner invitation to {owner_email}: {e}")
                    self._record("owner_invitations", owner_email, e)

        results["errors"] = len(self._failed)
        return results
