"""Admin workspace backup/restore endpoints — super admin can target any workspace by ID."""

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, File, Form, HTTPException, Query, Response, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import UUID4

from marvin.db.db_setup import release_connection
from marvin.repos.seed.workspace_exporter import WorkspaceExporter
from marvin.repos.seed.workspace_seed_loader import WorkspaceSeedLoader
from marvin.routes._base import BaseAdminController, controller
from marvin.services.backup_engine.layout import bundle_slug
from marvin.services.group import backup_encryption

router = APIRouter(prefix="/backups")


def _backup_meta(path: Path) -> dict:
    stat = path.stat()
    return {
        "filename": path.name,
        "size": stat.st_size,
        "created_at": datetime.fromtimestamp(stat.st_mtime, UTC).isoformat(timespec="seconds"),
    }


@controller(router)
class AdminBackupsController(BaseAdminController):
    """Admin-level workspace backup and import — targets any workspace by ID."""

    @router.post("/workspaces/{workspace_id}", summary="Admin: Create Workspace Backup")
    def create_backup(self, workspace_id: UUID4) -> dict:
        """Create a backup bundle for any workspace and persist to BACKUP_DIR.

        Args:
            workspace_id: ID of the workspace to export

        Returns:
            {filename, size, created_at, download_url}
        """
        from marvin.repos.all_repositories import get_repositories

        workspace_repos = get_repositories(self.repos.session, group_id=workspace_id)
        workspace = workspace_repos.groups.get_one(workspace_id)
        if not workspace:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")

        exporter = WorkspaceExporter(workspace_repos)
        zip_path = exporter.export_workspace_bundle(temp_dir=self.directories.BACKUP_DIR)

        meta = _backup_meta(zip_path)
        meta["download_url"] = f"/api/admin/backups/{zip_path.name}"
        meta["workspace_slug"] = workspace.slug
        meta["incomplete"] = exporter.incomplete  # what the bundle could not take; empty when whole
        return meta

    @router.get("/workspaces/{workspace_id}/key", summary="Admin: Get/Create Workspace Backup Key")
    def get_backup_key(self, workspace_id: UUID4) -> dict:
        """Return the workspace's backup key, minting it on first request.

        Secret values in a backup are encrypted with this key. Save it somewhere safe — restoring
        the secrets onto another instance requires supplying it. It is never included in a bundle.

        Returns:
            {workspace_slug, backup_key, filename}
        """
        from marvin.repos.all_repositories import get_repositories
        from marvin.repos.seed.bundle_keys import get_or_create_backup_key

        workspace_repos = get_repositories(self.repos.session, group_id=workspace_id)
        workspace = workspace_repos.groups.get_one(workspace_id)
        if not workspace:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")

        key = get_or_create_backup_key(self.repos.session, workspace_id)
        return {
            "workspace_slug": workspace.slug,
            "backup_key": key,
            "filename": f"marvin-backup-key-{workspace.slug}.txt",
        }

    @router.get("", summary="Admin: List All Backups")
    def list_backups(self, workspace_slug: str | None = None) -> list:
        """List backup zips, newest first.

        Args:
            workspace_slug: When provided, only return backups for that workspace.

        Returns:
            List of {filename, size, created_at, workspace_slug} dicts
        """
        backup_dir = self.directories.BACKUP_DIR
        if not backup_dir.exists():
            return []

        slugs = [workspace_slug] if workspace_slug else []
        if workspace_slug:  # a renamed workspace's backups still carry its old slug
            from marvin.services.group.workspace_rename import find_group_by_slug, former_slugs

            group = find_group_by_slug(self.repos.session, workspace_slug)
            if group is not None:
                slugs = list(dict.fromkeys([group.slug or workspace_slug, *former_slugs(self.repos.session, group.id)]))
        patterns = [f"{slug}-backup-*" for slug in slugs] or ["*"]
        found = {p for pattern in patterns for p in backup_encryption.bundle_files(backup_dir, pattern)}
        zips = sorted(found, key=lambda p: p.stat().st_mtime, reverse=True)

        result = []
        for p in zips:
            meta = _backup_meta(p)
            # The workspace slug a bundle is named for (slug-backup-date-token.zip); "" for a name that is not one
            meta["workspace_slug"] = bundle_slug(p.name) if "-backup-" in p.name else ""
            result.append(meta)

        return result

    @router.get("/{filename}", summary="Admin: Download Backup")
    def download_backup(self, filename: str) -> Response:
        """Download any named backup zip.

        Args:
            filename: Zip filename as returned by list_backups or create_backup

        Returns:
            Zip file download
        """
        if not backup_encryption.is_bundle_filename(filename) or "/" in filename or "\\" in filename or ".." in filename:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid filename")

        zip_path = self.directories.BACKUP_DIR / filename
        if not zip_path.exists():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Backup not found")

        release_connection(self.session)  # the file streams after this returns
        return FileResponse(
            path=str(zip_path),
            media_type="application/octet-stream" if filename.endswith(".age") else "application/zip",
            filename=filename,
        )

    @router.post("/workspaces/{workspace_id}/import", summary="Admin: Import Workspace Bundle")
    def import_workspace_bundle(
        self,
        workspace_id: UUID4,
        file: UploadFile = File(...),
        overwrite: bool = Query(
            False,
            description=(
                "When true, existing records matched by slug are updated. "
                "⚠️ Overwrites entries, collections, resources, and assets. "
                "Junction rows are cleared and rebuilt from the bundle."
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
        """Import a workspace bundle into a specific workspace.

        Args:
            workspace_id: ID of the target workspace
            file: Zip bundle file
            overwrite: When True, existing records matched by slug are updated
            backup_key: Per-workspace backup key for decrypting secret values

        Returns:
            Import counts by type
        """
        from marvin.repos.all_repositories import get_repositories

        workspace_repos = get_repositories(self.repos.session, group_id=None)
        workspace = workspace_repos.groups.get_one(workspace_id)
        if not workspace:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")

        zip_path = self.directories.TEMP_DIR / f"{uuid4()}-admin-import.zip"
        try:
            content = file.file.read()
            zip_path.write_bytes(content)
            if backup_encryption.is_age_file(zip_path):
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=backup_encryption.ENCRYPTED_BUNDLE_MESSAGE)

            loader = WorkspaceSeedLoader(workspace_repos)
            results = loader.load_seed_zip(zip_path, overwrite=overwrite, target_group_id=str(workspace_id), backup_key=backup_key)

            return {"imported": results, "failed": loader.failed}
        finally:
            zip_path.unlink(missing_ok=True)
