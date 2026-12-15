"""Exports asset records."""

from typing import Any

from marvin.repos.seed.bundle_columns import export_columns


class AssetExport:
    """Asset records."""

    def _export_assets(self) -> list[dict[str, Any]]:
        """Export all asset metadata (no binary files).

        Returns:
            List of asset dicts in seed format
        """
        assets = self.repos.assets.get_all(
            limit=None,
            order_by="slug",
        )

        from marvin.db.models.platform import Assets

        slugs = {str(a.id): a.slug for a in assets}
        exported = []
        for asset in assets:
            row = self.repos.session.get(Assets, asset.id)
            asset_dict = {
                **export_columns(row, "assets"),
                "name": asset.name,
                "slug": asset.slug,
                "originalFilename": asset.original_filename,
                # filename + checksum are NOT NULL on the asset — carry them so the bundle is
                # self-complete and restores on any backend without the importer having to derive.
                "filename": asset.filename,
                "checksum": asset.checksum,
                "extension": asset.extension,
                "fileSize": asset.file_size,
                "mimeType": asset.mime_type,
                "assetType": asset.asset_type,
                "storageProvider": asset.storage_provider,
                "storageKey": asset.storage_key,
            }

            if asset.width is not None:
                asset_dict["width"] = asset.width
            if asset.height is not None:
                asset_dict["height"] = asset.height
            if asset.public_url:
                asset_dict["publicUrl"] = asset.public_url
            if asset.alt_text:
                asset_dict["altText"] = asset.alt_text
            if asset.description:
                asset_dict["description"] = asset.description
            if asset.metadata_json:
                asset_dict["metadataJson"] = asset.metadata_json
            tag_slugs = list(getattr(asset, "tags", None) or [])
            if tag_slugs:
                asset_dict["tags"] = tag_slugs
            if source_slug := slugs.get(str(row.source_asset_id)):
                asset_dict["sourceAssetSlug"] = source_slug

            exported.append(asset_dict)

        return exported
