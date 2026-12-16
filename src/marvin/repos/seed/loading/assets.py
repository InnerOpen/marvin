"""Restores assets and their files."""

import zipfile
from datetime import UTC
from io import BytesIO
from pathlib import Path
from typing import Any

from marvin.repos.seed.bundle_columns import import_columns


class AssetRestore:
    """Assets, their files, and the links between an asset and its source."""

    def _may_reference_key(self, key: str) -> bool:
        """Whether an asset row may point at `key` without the bundle carrying its bytes: a plain relative key, not a
        character-library file, and not one another workspace's asset already holds."""
        from marvin.db.models.platform import Assets
        from marvin.services.storage.keys import LIBRARY_CODE

        parts = str(key).replace("\\", "/").split("/")
        if any(part in ("", ".", "..") for part in parts) or parts[0] == LIBRARY_CODE:
            return False
        theirs = self.repos.session.query(Assets.id).filter(Assets.storage_key == key, Assets.group_id != self.repos.group_id)
        return theirs.first() is None

    def _import_assets(self, assets_data: list[dict[str, Any]], zip_file: zipfile.ZipFile | None) -> int:
        """Import assets, uploading binaries from zip if available.

        Args:
            assets_data: List of asset metadata dicts from seed
            zip_file: Open ZipFile containing binaries under files/, or None

        Returns:
            Count of assets imported
        """
        from datetime import datetime

        from marvin.services.assets.asset_storage_service import AssetRejected, AssetStorageService, check_allowed
        from marvin.services.storage.keys import object_metadata

        storage_service: AssetStorageService | None = None  # built on the first file: the workspace's own bucket or the platform's
        zip_names = set(zip_file.namelist()) if zip_file else set()
        user_id = self._get_seed_user_id()
        count = 0

        for asset in assets_data:
            slug = asset["slug"]

            existing = self.repos.assets.multi_query({"slug": slug})
            if existing and not self._overwrite:
                self.logger.debug(f"Asset already exists: {slug}")
                continue

            zip_path = f"files/{asset['storageKey']}"
            has_binary = zip_file is not None and zip_path in zip_names

            # checksum is NOT NULL but the bundle doesn't carry it — compute from the binary when we
            # have it, else derive a stable value from the storage key. Keeps restore backend-portable.
            import hashlib

            checksum_val = asset.get("checksum")

            if has_binary:
                assert zip_file is not None  # has_binary is only set when a zip is present
                try:
                    raw_bytes = zip_file.read(zip_path)
                    check_allowed(len(raw_bytes), asset.get("mimeType") or "application/octet-stream")  # as an upload is checked
                    binary_data = BytesIO(raw_bytes)
                    checksum_val = checksum_val or hashlib.sha256(raw_bytes).hexdigest()

                    storage_service = storage_service or AssetStorageService.for_workspace(self.repos)
                    filename = asset.get("originalFilename") or f"{slug}.{asset.get('extension', 'bin')}"
                    mime_type = asset.get("mimeType", "application/octet-stream")
                    new_storage_key = storage_service.generate_storage_key(self.repos.group_id, filename, mime_type, datetime.now(UTC))

                    storage_service.storage.put(new_storage_key, binary_data, mime_type, object_metadata(filename))
                    new_public_url = storage_service.public_url(self.repos.group_id, new_storage_key)
                except AssetRejected as e:
                    self.logger.error(f"An asset was not restored, the platform's upload limits refuse it (named in the result's failed list): {e}")
                    self._record("assets", slug, e)
                    continue
                except Exception as e:
                    self.logger.error(f"Failed to store binary for asset {slug}: {e}")
                    self._record("assets", slug, f"its file could not be stored: {e}")
                    continue
            else:
                new_storage_key = asset.get("storageKey", "")
                # The row keeps the key the bundle names, so the key decides which file this asset serves and deletes.
                if not existing and not self._may_reference_key(new_storage_key):
                    self.logger.warning(f"Asset file not in the bundle and its key is not this workspace's to use, skipping: {slug}")
                    continue
                if zip_file is not None:
                    self.logger.warning(f"Asset binary not found in bundle, keeping the row without its file: {slug}")
                new_public_url = None  # validator computes correct URL at read time

            if not user_id:
                self.logger.warning(f"No user found for asset creation, skipping: {slug}")
                continue

            create_data = {
                "group_id": self.repos.group_id,
                "slug": slug,
                "name": asset.get("name", slug),
                "original_filename": asset.get("originalFilename"),
                # `filename` is NOT NULL but older/portable bundles may not carry it — derive from the
                # original filename (the same stem the uploader would compute) so restore works on any
                # backend (Postgres enforces the NOT NULL that SQLite let slide).
                "filename": asset.get("filename") or Path(asset.get("originalFilename") or slug).stem,
                "checksum": checksum_val or hashlib.sha256((new_storage_key or slug).encode()).hexdigest(),
                "extension": asset.get("extension"),
                "file_size": asset.get("fileSize"),
                "mime_type": asset.get("mimeType"),
                "asset_type": asset.get("assetType"),
                # Bytes from the bundle were just stored on the provider uploads go to; without them the
                # row keeps pointing where the bundle's copy lived.
                "storage_provider": storage_service.stored_as if has_binary and storage_service else asset.get("storageProvider", "local"),
                "storage_key": new_storage_key,
                "public_url": new_public_url,
                "alt_text": asset.get("altText"),
                "description": asset.get("description"),
                "width": asset.get("width"),
                "height": asset.get("height"),
                "metadata_json": asset.get("metadataJson"),
                "uploaded_by": user_id,
                **import_columns(asset, "assets"),
            }
            create_data = {k: v for k, v in create_data.items() if v is not None}

            from marvin.db.models.platform import AssetTags

            tag_slugs = asset.get("tags", [])

            try:
                if existing and self._overwrite:
                    if has_binary:
                        update_data = {
                            "storage_key": new_storage_key,
                            "storage_provider": storage_service.stored_as,
                            "file_size": asset.get("fileSize"),
                            "public_url": None,
                            "metadata_json": asset.get("metadataJson"),
                            "alt_text": asset.get("altText"),
                            "description": asset.get("description"),
                            "name": asset.get("name", slug),
                        }
                    else:
                        update_data = {
                            "name": asset.get("name", slug),
                            "alt_text": asset.get("altText"),
                            "description": asset.get("description"),
                            "metadata_json": asset.get("metadataJson"),
                        }
                    update_data.update(import_columns(asset, "assets"))
                    update_data = {k: v for k, v in update_data.items() if v is not None}
                    self.repos.assets.update(existing[0].id, update_data)
                    self.logger.info(f"Overwrote asset: {slug}")
                    asset_id = existing[0].id
                    self.repos.session.query(AssetTags).filter(AssetTags.asset_id == asset_id).delete()
                    self.repos.session.commit()
                else:
                    created = self.repos.assets.create(create_data)
                    self.logger.info(f"Imported asset: {slug}")
                    asset_id = created.id
                if tag_slugs:
                    self._link_tags(AssetTags, "asset_id", asset_id, tag_slugs)
                count += 1
            except Exception as e:
                self.repos.session.rollback()
                self.logger.error(f"Failed to create asset record {slug}: {e}")
                self._record("assets", slug, e)

        self._link_asset_sources(assets_data)
        return count

    def _link_asset_sources(self, assets_data: list[dict[str, Any]]) -> None:
        """Which picture each was made from, once all of them have their new ids."""
        from marvin.db.models.platform import Assets

        rows = self.repos.session.query(Assets).filter(Assets.group_id == self.repos.group_id).all()
        by_slug = {row.slug: row for row in rows}
        for data in assets_data:
            child, source = by_slug.get(data["slug"]), by_slug.get(data.get("sourceAssetSlug"))
            if child is not None and source is not None and (self._overwrite or child.source_asset_id is None):
                child.source_asset_id = source.id
        self.repos.session.commit()
