"""Exports secrets when a backup key is set."""

from typing import Any

from marvin.repos.seed import bundle_status


class SecretExport:
    """Secrets, re-encrypted with the backup key."""

    def _export_secrets(self) -> list[dict[str, Any]]:
        """Export workspace secrets with values wrapped by the per-workspace backup key.

        Names/slugs/descriptions travel in the clear so a keyless restore can still recreate the
        secret shells; only the value is encrypted under the backup key. A secret whose value can't
        be resolved (e.g. an external backend miss) is exported metadata-only.
        """
        from marvin.db.models.groups.secrets import WorkspaceSecret
        from marvin.repos.seed.bundle_keys import encrypt_secret_value, get_or_create_backup_key
        from marvin.services.secrets import get_secret_backend

        rows = self.repos.session.query(WorkspaceSecret).filter(WorkspaceSecret.group_id == self.repos.group_id).order_by(WorkspaceSecret.slug).all()
        if not rows:
            return []

        backup_key = get_or_create_backup_key(self.repos.session, self.repos.group_id)
        backend = get_secret_backend()

        exported = []
        for secret in rows:
            item: dict[str, Any] = {"name": secret.name, "slug": secret.slug, "description": secret.description}
            try:
                value = backend.get(secret.slug, self.repos.group_id)
            except Exception as e:
                self.logger.exception(f"Could not read secret '{secret.slug}' for export")
                self.incomplete.append(bundle_status.gap("secret", secret.slug, e))
                value = None

            if value is not None:
                item["encryptedBackupValue"] = encrypt_secret_value(value, backup_key)
            else:
                self.logger.warning(f"Secret '{secret.slug}' exported as metadata-only (value could not be resolved)")
                if not any(g["kind"] == "secret" and g["ref"] == secret.slug for g in self.incomplete):  # a read error was recorded above
                    self.incomplete.append(bundle_status.gap("secret", secret.slug, "no value found in the secret backend"))

            exported.append(item)

        return exported
