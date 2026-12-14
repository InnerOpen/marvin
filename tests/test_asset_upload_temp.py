"""An upload is copied to its temporary file in pieces, and the file is gone however the upload ends."""

import io
import tempfile
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from marvin.services.assets.asset_storage_service import AssetStorageService


def test_a_failed_read_leaves_no_temporary_file(monkeypatch, tmp_path):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))

    class _Broken(io.BytesIO):
        def read(self, size=-1):
            assert size != -1, "read in pieces, not whole"
            raise OSError("connection dropped")

    service = AssetStorageService.__new__(AssetStorageService)
    service.repos = SimpleNamespace(groups=SimpleNamespace(get_one=lambda gid: object()))
    upload = SimpleNamespace(filename="a.png", file=_Broken())

    with pytest.raises(OSError):
        service.upload_asset(upload, None, uuid.uuid4(), uuid.uuid4())
    assert list(Path(tmp_path).iterdir()) == []
