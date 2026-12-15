"""Restores secrets from a bundle that carries them."""

from typing import Any


class SecretRestore:
    """Secrets, re-encrypted with this installation's key."""

    def _resolve_backup_key(self) -> str | None:
        """The operator-supplied backup key, or the workspace's stored key (same-workspace restore)."""
        if self._backup_key:
            return self._backup_key
        from marvin.repos.seed.bundle_keys import get_stored_backup_key

        return get_stored_backup_key(self.repos.session, self.repos.group_id)

    def _store_secret_value(self, row, slug: str, value: str) -> bool:
        """Persist a decrypted secret value using the configured backend (mirrors the secrets API). The row must
        already be flushed: the database backend writes into it. False when the backend refused it."""
        from marvin.services.secrets import get_secret_backend

        try:
            get_secret_backend().set(slug, value, self.repos.group_id, self.repos.session)
        except Exception as e:
            self.logger.error(f"Failed to store secret '{slug}' in backend: {e}")
            self._record("secrets", slug, f"the value could not be stored, the secret is a shell to re-enter: {type(e).__name__}")
            return False
        return True

    def _import_secrets(self, secrets_data: list[dict[str, Any]]) -> int:
        """Recreate workspace secrets, decrypting values with the backup key when available.

        Without a usable key (or for metadata-only entries) a secret is created as a valueless shell
        that the operator re-enters later. Existing secrets are skipped unless overwrite.
        """
        from marvin.db.models.groups.secrets import WorkspaceSecret
        from marvin.repos.seed.bundle_keys import decrypt_secret_value

        backup_key = self._resolve_backup_key()
        count = 0
        shells = 0

        for s in secrets_data:
            slug = s.get("slug")
            if not slug:
                continue
            existing = self.repos.session.query(WorkspaceSecret).filter_by(group_id=self.repos.group_id, slug=slug).first()
            if existing and not self._overwrite:
                self.logger.debug(f"Secret already exists: {slug}")
                continue

            value = None
            token = s.get("encryptedBackupValue")
            if token and backup_key:
                try:
                    value = decrypt_secret_value(token, backup_key)
                except Exception:  # a wrong key restores a shell by design (test_restore_with_wrong_key_creates_shell_not_error)
                    self.logger.warning(f"Could not decrypt secret '{slug}' with the provided backup key")

            try:
                row = existing or WorkspaceSecret(
                    session=self.repos.session,
                    group_id=self.repos.group_id,
                    name=s.get("name", slug),
                    slug=slug,
                    encrypted_value="_backend_managed_",
                )
                row.name = s.get("name", slug)
                row.description = s.get("description")
                if not existing:
                    self.repos.session.add(row)
                    self.repos.session.flush()
                if value is None:
                    shells += 1
                elif not self._store_secret_value(row, slug, value):
                    self.repos.session.commit()  # it stays a shell to re-enter, but is not counted as restored
                    continue
                self.repos.session.commit()
                count += 1
                self.logger.info(f"Imported secret: {slug}{'' if value is not None else ' (no value — needs re-entry)'}")
            except Exception as e:
                self.repos.session.rollback()
                self.logger.error(f"Failed to import secret {slug}: {e}")
                self._record("secrets", slug, e)

        if shells:
            self.logger.warning(f"{shells} secret(s) imported without a value (no/invalid backup key) — re-enter them in the workspace")
        return count
