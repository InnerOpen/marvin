"""Workspace import/export/backup endpoints.

Export and backups are workspace-admin only: a bundle carries webhook URLs and headers, integration
and SMTP config, variables, and secrets (wrapped by the backup key). Revealing the key and importing
need OWNER.
"""

import json
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, File, Form, HTTPException, Query, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from marvin.db.db_setup import release_connection
from marvin.repos.seed.workspace_exporter import WorkspaceExporter
from marvin.repos.seed.workspace_seed_loader import WorkspaceSeedLoader
from marvin.routes._base import BaseUserController, controller
from marvin.routes._base.checks import require_workspace_admin
from marvin.schemas.platform.backup_encryption import BackupEncryptionRead, BackupEncryptionUpdate
from marvin.services.backup_engine.layout import DATED_BUNDLE
from marvin.services.group import backup_encryption

router = APIRouter(prefix="/workspace")


def _backup_meta(path: Path) -> dict:
    stat = path.stat()
    return {
        "filename": path.name,
        "size": stat.st_size,
        "created_at": datetime.fromtimestamp(stat.st_mtime, UTC).isoformat(timespec="seconds"),
    }


@controller(router)
class WorkspaceController(BaseUserController):
    """Workspace import/export/backup routes."""

    @router.get("/export", summary="Export Workspace")
    def export_workspace(self, include_system_types: bool = False) -> Response:
        """Export the current workspace to JSON format.

        The exported JSON can be used as a seed file for workspace restoration
        or migration to another instance.

        Args:
            include_system_types: Whether to include system entry types in export

        Returns:
            JSON response with workspace data
        """
        require_workspace_admin(self.user, self.group_id)
        exporter = WorkspaceExporter(self.repos)
        export_data = exporter.export_workspace(include_system_types=include_system_types)

        return JSONResponse(
            content=export_data,
            headers={
                "Content-Disposition": 'attachment; filename="workspace-export.json"',
            },
        )

    @router.get("/export/pretty", summary="Export Workspace (Pretty)", deprecated=True)
    def export_workspace_pretty(self, include_system_types: bool = False) -> Response:
        """Export workspace with pretty-printed JSON. Deprecated: same payload as `/export`.

        Args:
            include_system_types: Whether to include system entry types

        Returns:
            Pretty-printed JSON response
        """
        require_workspace_admin(self.user, self.group_id)
        exporter = WorkspaceExporter(self.repos)
        export_data = exporter.export_workspace(include_system_types=include_system_types)

        pretty_json = json.dumps(export_data, indent=2, ensure_ascii=False)

        return Response(
            content=pretty_json,
            media_type="application/json",
            headers={
                "Content-Disposition": 'attachment; filename="workspace-export.json"',
            },
        )

    @router.post("/backups", summary="Create Workspace Backup")
    def create_backup(self, include_system_types: bool = False) -> dict:
        """Create a backup bundle and persist it to BACKUP_DIR.

        Returns metadata and a stable download URL for the created file.

        Args:
            include_system_types: Whether to include system entry types

        Returns:
            {filename, size, created_at, download_url}
        """
        require_workspace_admin(self.user, self.group_id)
        exporter = WorkspaceExporter(self.repos)
        try:
            zip_path = exporter.export_workspace_bundle(
                include_system_types=include_system_types,
                temp_dir=self.directories.BACKUP_DIR,
            )
        except backup_encryption.BackupEncryptionError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

        meta = _backup_meta(zip_path)
        meta["download_url"] = f"/api/platform/workspace/backups/{zip_path.name}"
        meta["incomplete"] = exporter.incomplete  # what the bundle could not take; empty when whole
        return meta

    @router.get("/backup-key", summary="Get/Create Workspace Backup Key")
    def get_backup_key(self) -> dict:
        """Return this workspace's backup key, minting it on first request.

        Backed-up secret values are encrypted with this key. Keep it safe — restoring the secrets
        onto another instance requires supplying it. It is never included in a bundle.

        Requires workspace OWNER or platform SUPER_ADMIN — it unlocks every secret in any backup of
        this workspace, so it is gated exactly like import.

        Returns:
            {workspace_slug, backup_key, filename}
        """
        from fastapi import HTTPException
        from fastapi import status as http_status

        from marvin.db.models.users.roles import PlatformRole, WorkspaceRole
        from marvin.repos.seed.bundle_keys import get_or_create_backup_key

        is_super_admin = self.user.platform_role == PlatformRole.SUPER_ADMIN
        is_owner = self.user.has_workspace_role(self.group_id, WorkspaceRole.OWNER)
        if not (is_super_admin or is_owner):
            raise HTTPException(
                status_code=http_status.HTTP_403_FORBIDDEN,
                detail="Revealing the workspace backup key requires OWNER or SUPER_ADMIN role.",
            )

        workspace = self.repos.groups.get_one(self.group_id)
        key = get_or_create_backup_key(self.repos.session, self.group_id)
        slug = workspace.slug if workspace else "workspace"
        return {
            "workspace_slug": slug,
            "backup_key": key,
            "filename": f"marvin-backup-key-{slug}.txt",
        }

    @router.get("/backup-encryption", response_model=BackupEncryptionRead, summary="Get the workspace's backup keys")
    def get_backup_encryption(self) -> BackupEncryptionRead:
        """The public keys this workspace's backup bundles are encrypted to (none: bundles are not encrypted by the workspace)."""
        require_workspace_admin(self.user, self.group_id)
        return BackupEncryptionRead.model_validate(backup_encryption.describe(self.repos.session, self.group_id))

    @router.put("/backup-encryption", response_model=BackupEncryptionRead, summary="Set the workspace's backup keys")
    def set_backup_encryption(self, body: BackupEncryptionUpdate) -> BackupEncryptionRead:
        """Replace the public keys this workspace's bundles are encrypted to. OWNER or SUPER_ADMIN only.

        Only public keys are stored (age `age1...` or SSH). Bundles made from now on are written as `<name>.zip.age` and open only with one of
        these keys (and the platform's recovery key, if `includePlatformKey` and the operator set one): a lost key is a lost backup. Bundles
        already written are not changed. An empty list turns the workspace's encryption off. Importing an encrypted bundle needs it
        decrypted first.
        """
        from fastapi import HTTPException
        from fastapi import status as http_status

        from marvin.db.models.users.roles import PlatformRole, WorkspaceRole

        if not (self.user.platform_role == PlatformRole.SUPER_ADMIN or self.user.has_workspace_role(self.group_id, WorkspaceRole.OWNER)):
            raise HTTPException(
                status_code=http_status.HTTP_403_FORBIDDEN, detail="Changing the workspace's backup keys requires OWNER or SUPER_ADMIN role."
            )
        before = backup_encryption.describe(self.repos.session, self.group_id)
        try:
            after = backup_encryption.save(
                self.repos.session,
                self.group_id,
                [{"key": r.key, "label": r.label} for r in body.recipients],
                body.include_platform_key,
            )
        except backup_encryption.BackupEncryptionError as exc:
            raise HTTPException(status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        self._announce_backup_key_change(before, after)
        return BackupEncryptionRead.model_validate(after)

    def _announce_backup_key_change(self, before: dict, after: dict) -> None:
        """workspace_settings_changed when who can open the workspace's backups changes: key fingerprints, never a key's text."""
        from marvin.services.event_bus_service.event_types import EventOperation, EventTypes, EventWorkspaceSettingsData

        old = {r["fingerprint"] for r in before["recipients"]}
        new = {r["fingerprint"] for r in after["recipients"]}
        if old == new and before["includePlatformKey"] == after["includePlatformKey"]:
            return
        parts = [f"{len(old)} to {len(new)} key(s)"]
        if before["includePlatformKey"] != after["includePlatformKey"]:
            parts.append("platform key " + ("included" if after["includePlatformKey"] else "left out"))
        self.event_bus.dispatch(
            integration_id="workspace_backups",
            group_id=self.group_id,
            event_type=EventTypes.workspace_settings_changed,
            document_data=EventWorkspaceSettingsData(
                operation=EventOperation.update, workspace_id=self.group_id, changed_fields=["backup_encryption"]
            ),
            message=("Backup keys: " + ", ".join(parts))[:1000],
            user_id=self.user.id,
            entity_id=self.group_id,
            entity_type="workspace",
        )

    def _backup_prefixes(self) -> tuple[str, ...]:
        """Filename prefixes of this workspace's backup zips: its slug, and any it had before a rename."""
        from marvin.services.group.workspace_rename import former_slugs

        workspace = self.repos.groups.get_one(self.group_id)
        if not workspace or not workspace.slug:
            return ()
        return tuple(f"{slug}-backup-" for slug in [workspace.slug, *former_slugs(self.repos.session, self.group_id)])

    @staticmethod
    def _is_own_backup(filename: str, prefixes: tuple[str, ...]) -> bool:
        """A bundle is named ``<slug>-backup-<date>-…``, so its owner is what precedes the dated marker: a bare prefix
        test would give workspace ``a`` the bundles of ``a-backup-x``. A name without one is matched by prefix. With no
        slug to go by, nothing is filtered."""
        if not prefixes:
            return True
        if dated := DATED_BUNDLE.match(filename):
            return f"{dated['slug']}-backup-" in prefixes
        return filename.startswith(prefixes)

    @router.get("/backups", summary="List Workspace Backups")
    def list_backups(self) -> list:
        """List all backup zips for the current workspace, newest first.

        Returns:
            List of {filename, size, created_at} dicts
        """
        require_workspace_admin(self.user, self.group_id)
        prefixes = self._backup_prefixes()

        backup_dir = self.directories.BACKUP_DIR
        if not backup_dir.exists():
            return []

        zips = sorted(backup_encryption.bundle_files(backup_dir), key=lambda p: p.stat().st_mtime, reverse=True)

        zips = [p for p in zips if self._is_own_backup(p.name, prefixes)]

        return [_backup_meta(p) for p in zips]

    @router.get("/backups/{filename}", summary="Download Workspace Backup")
    def download_backup(self, filename: str) -> Response:
        """Download a named backup zip.

        Validates the filename (must be .zip, no path traversal, must match
        the current workspace's slug prefix).

        Args:
            filename: Zip filename as returned by create_backup / list_backups

        Returns:
            Zip file download
        """
        require_workspace_admin(self.user, self.group_id)
        from fastapi import HTTPException, status

        if not backup_encryption.is_bundle_filename(filename) or "/" in filename or "\\" in filename or ".." in filename:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid filename")

        prefixes = self._backup_prefixes()
        if not self._is_own_backup(filename, prefixes):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

        zip_path = self.directories.BACKUP_DIR / filename
        if not zip_path.exists():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Backup not found")

        release_connection(self.session)  # the file streams after this returns
        return FileResponse(
            path=str(zip_path),
            media_type="application/octet-stream" if filename.endswith(".age") else "application/zip",
            filename=filename,
        )

    @router.post("/import", summary="Import Workspace Bundle")
    def import_workspace(
        self,
        file: UploadFile = File(...),
        overwrite: bool = Query(
            False,
            description=(
                "When true, existing records matched by slug are updated with bundle data. "
                "⚠️ This will overwrite entries, collections, resources, and assets "
                "that exist in the workspace. Entry junction rows (→asset, →collection, "
                "→resource) are cleared and rebuilt from the bundle."
            ),
        ),
        backup_key: str | None = Form(
            None,
            description=(
                "Per-workspace backup key to decrypt secret values. Omit to restore secrets as "
                "valueless shells; when restoring into the workspace that made the backup, the "
                "stored key is tried automatically."
            ),
        ),
    ) -> dict:
        """Import a workspace bundle into the current workspace.

        Requires workspace OWNER or SUPER_ADMIN role.

        Args:
            file: Zip bundle file (from /backups)
            overwrite: When True, existing records matched by slug are updated
            backup_key: Per-workspace backup key for decrypting secret values

        Returns:
            Import counts by type
        """
        from fastapi import HTTPException
        from fastapi import status as http_status

        from marvin.db.models.users.roles import PlatformRole, WorkspaceRole

        is_super_admin = self.user.platform_role == PlatformRole.SUPER_ADMIN
        is_owner = self.user.has_workspace_role(self.group_id, WorkspaceRole.OWNER)

        if not (is_super_admin or is_owner):
            raise HTTPException(
                status_code=http_status.HTTP_403_FORBIDDEN,
                detail="Importing a workspace bundle requires OWNER or SUPER_ADMIN role.",
            )

        zip_path = self.directories.TEMP_DIR / f"{uuid4()}-import.zip"
        try:
            content = file.file.read()
            zip_path.write_bytes(content)
            if backup_encryption.is_age_file(zip_path):
                raise HTTPException(status_code=http_status.HTTP_400_BAD_REQUEST, detail=backup_encryption.ENCRYPTED_BUNDLE_MESSAGE)

            from marvin.repos.all_repositories import get_repositories

            instance_repos = get_repositories(self.repos.session, group_id=None)
            loader = WorkspaceSeedLoader(instance_repos)
            try:
                results = loader.load_seed_zip(zip_path, overwrite=overwrite, target_group_id=self.group_id, backup_key=backup_key)
            except zipfile.BadZipFile:
                raise HTTPException(
                    status_code=http_status.HTTP_400_BAD_REQUEST, detail="The uploaded file is not a workspace bundle (zip)."
                ) from None

            return {"imported": results, "failed": loader.failed}
        finally:
            zip_path.unlink(missing_ok=True)
