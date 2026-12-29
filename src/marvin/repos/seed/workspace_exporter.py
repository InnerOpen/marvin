"""Workspace exporter for dumping workspace data to JSON format."""

import json
import zipfile
from pathlib import Path
from typing import Any

from marvin.core.root_logger import get_logger
from marvin.repos.repository_factory import AllRepositories
from marvin.repos.seed import bundle_status
from marvin.repos.seed.exporting.ai import AIExport
from marvin.repos.seed.exporting.assets import AssetExport
from marvin.repos.seed.exporting.automation import AutomationExport
from marvin.repos.seed.exporting.connections import ConnectionExport
from marvin.repos.seed.exporting.content import ContentExport
from marvin.repos.seed.exporting.emails import EmailExport
from marvin.repos.seed.exporting.rows import RowExport
from marvin.repos.seed.exporting.secrets import SecretExport
from marvin.repos.seed.exporting.workspace import WorkspaceExport


class WorkspaceExporter(
    WorkspaceExport,
    AssetExport,
    ContentExport,
    AIExport,
    SecretExport,
    ConnectionExport,
    AutomationExport,
    EmailExport,
    RowExport,
):
    """Exports complete workspace data to JSON format.

    Produces the same format that WorkspaceSeedLoader imports:
    - collections
    - entry_types (workspace-scoped only)
    - entries (with collection, asset, and resource assignments)
    - assets (metadata only, no binary files)
    - resources
    """

    def __init__(self, repos: AllRepositories, logger=None):
        """Initialize exporter with repository access.

        Args:
            repos: Repository factory for database operations
            logger: Optional logger instance
        """
        self.repos = repos
        self.logger = logger or get_logger(__name__)
        self.incomplete: list[bundle_status.Incomplete] = []
        """What the last export could not take (skipped assets, unreadable secrets, entries dropped); empty when it is whole."""

    def export_workspace(self, include_system_types: bool = False) -> dict[str, Any]:
        """Export complete workspace data to JSON-serializable dict.

        Args:
            include_system_types: Whether to include system entry types in export

        Returns:
            Dictionary with workspace data in seed format
        """
        self.logger.info("Exporting workspace data...")
        self.incomplete = []

        export_data: dict[str, Any] = {
            "version": 1,
            "workspace": self._export_workspace_metadata(),
            "site": self._export_site_preferences(),
            "collections": self._export_collections(),
            "tags": self._export_tags(),
            "entry_types": self._export_entry_types(include_system_types),
            "entries": self._export_entries(),
            "assets": self._export_assets(),
            "resources": self._export_resources(),
            "variables": self._export_variables(),
            "ai_settings": self._export_ai_settings(),
            "secrets": self._export_secrets(),
            # Connections & config (credentials travel via the secrets section above, referenced by
            # secret_ref). Apprise notifications are an integration, so they travel with "integrations".
            "integrations": self._export_integrations(),
            "ai_providers": self._export_ai_providers(),
            "mcp_servers": self._export_mcp_servers(),
            "smtp_profiles": self._export_smtp_profiles(),
            "webhooks": self._export_webhooks(),
            "agents": self._export_agents(),
            "incoming_webhooks": self._export_incoming_webhooks(),
            "automations": self._export_automations(),
            "scheduled_tasks": self._export_scheduled_tasks(),
            "forms": self._export_forms(),
            "email_templates": self._export_email_templates(),
            "email_subscriptions": self._export_email_subscriptions(),
            "integration_subscriptions": self._export_integration_subscriptions(),
            "notifications": self._export_notifications(),
            "packages": self._export_packages(),
        }

        self.logger.info(
            f"Export complete: {len(export_data['collections'])} collections, "
            f"{len(export_data['tags'])} tags, "
            f"{len(export_data['entry_types'])} entry types, "
            f"{len(export_data['entries'])} entries, "
            f"{len(export_data['assets'])} assets, "
            f"{len(export_data['resources'])} resources, "
            f"{len(export_data['variables'])} variables, "
            f"{len(export_data['secrets'])} secrets, "
            f"{'1' if export_data['ai_settings'] else '0'} AI settings, "
            f"{len(export_data['integrations'])} integrations, "
            f"{len(export_data['ai_providers'])} AI providers, "
            f"{len(export_data['mcp_servers'])} MCP servers, "
            f"{len(export_data['smtp_profiles'])} SMTP profiles, "
            f"{len(export_data['webhooks'])} webhooks, "
            f"{len(export_data['agents'])} agents, "
            f"{len(export_data['incoming_webhooks'])} incoming webhooks, "
            f"{len(export_data['automations'])} automations, "
            f"{len(export_data['scheduled_tasks'])} scheduled tasks, "
            f"{len(export_data['forms'])} forms, "
            f"{len(export_data['email_templates'])} email templates, "
            f"{len(export_data['email_subscriptions'])} email subscriptions, "
            f"{len(export_data['integration_subscriptions'])} integration subscriptions, "
            f"{len(export_data['packages'])} packages"
        )

        return export_data

    def export_workspace_bundle(self, include_system_types: bool = False, temp_dir: Path | None = None, label: str | None = None) -> Path:
        """Export workspace metadata + all asset binaries into a zip bundle.

        Args:
            include_system_types: Whether to include system entry types
            temp_dir: Directory to write the zip file into (defaults to system temp)
            label: Marks who made it in the name, before the token (`<slug>-backup-<date>-scheduled-<token>.zip`
                for the create_workspace_bundles task), so that task's retention never removes a bundle made by hand

        Returns:
            Path to the created zip file (`<name>.zip.age` when the workspace encrypts its bundles). What it could not take is on
            ``self.incomplete`` and in the zip's ``meta/backup-status.json`` (see bundle_status); the bundle is still written.
        """
        import secrets
        from datetime import UTC, datetime

        from marvin.services.storage.provider_factory import provider_for
        from marvin.services.storage.workspace import is_workspace_location, provider_for_location

        export_data = self.export_workspace(include_system_types=include_system_types)
        include_own_bucket = self._bundle_includes_own_bucket()

        workspace = self.repos.groups.get_one(self.repos.group_id)
        workspace_slug = workspace.slug if workspace else "workspace"

        if temp_dir is None:
            import tempfile

            temp_dir = Path(tempfile.gettempdir())

        token = secrets.token_hex(8)
        basename = f"{workspace_slug}-backup-{datetime.now(UTC).date().isoformat()}-{f'{label}-' if label else ''}{token}"
        zip_path = temp_dir / f"{basename}.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            json_content = json.dumps(export_data, indent=2, ensure_ascii=False)
            zf.writestr(f"{basename}.json", json_content)

            for asset in export_data["assets"]:
                storage_key = asset["storageKey"]
                location = asset.get("storageProvider")
                if is_workspace_location(location) and not include_own_bucket:
                    continue  # in the workspace's own bucket: bundles leave those out unless it asks (Workspace → Storage)
                try:
                    # Each asset from the provider it lives in (its row's storageProvider); a workspace bucket only
                    # if it is this workspace's.
                    if is_workspace_location(location):
                        file_data = provider_for_location(location, group_id=self.repos.group_id).get(storage_key)
                    else:
                        file_data = provider_for(location).get(storage_key)
                    zf.writestr(f"files/{storage_key}", file_data.read())
                except FileNotFoundError as e:
                    self.logger.warning(f"Asset binary missing from storage, skipping binary: {storage_key}")
                    self.incomplete.append(bundle_status.gap("asset", asset["slug"], e))
                except Exception as e:
                    self.logger.exception(f"Failed to read asset {storage_key}")
                    self.incomplete.append(bundle_status.gap("asset", asset["slug"], e))
            if self.incomplete:
                self.logger.error(f"Bundle is incomplete ({len(self.incomplete)} skipped): {self.incomplete[:5]}")
            zf.writestr(bundle_status.STATUS_MEMBER, bundle_status.status_document(self.incomplete))

        # A workspace that holds its own backup keys gets the bundle encrypted to them (`<name>.zip.age`, the plain zip removed).
        from marvin.services.group import backup_encryption

        zip_path = backup_encryption.seal_bundle(self.repos.session, self.repos.group_id, zip_path)
        self.logger.info(f"Bundle exported to: {zip_path}")
        return zip_path

    def _bundle_includes_own_bucket(self) -> bool:
        """Whether this workspace's bundles take the files in its own bucket (Workspace → Storage; off by default)."""
        from marvin.db.models.groups.storage_settings import WorkspaceStorageSettingsModel

        row = self.repos.session.query(WorkspaceStorageSettingsModel).filter_by(group_id=self.repos.group_id).one_or_none()
        return bool(row and row.bundle_includes_own_bucket)
