"""A media step that can't keep what it made fails the step with the reason, whichever step made it.

The keepers used to differ: some turned only `AssetRejected` into a step failure and let a `ValueError` (no uploader,
a workspace that has gone) escape as itself. Both are the step's failure now, for every one of them.
"""

from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image

from marvin.services.assets.asset_storage_service import AssetRejected
from marvin.services.automation.actions import media, media_documents
from marvin.services.automation.actions.base import AutomationActionError

PICTURE = SimpleNamespace(id="a1", name="Cat", filename="cat", extension="png")


def _png() -> bytes:
    out = BytesIO()
    Image.new("RGB", (4, 4)).save(out, "PNG")
    return out.getvalue()


PNG = _png()


def _op_copy():
    media._store(None, "g", "resize", {"width": 2}, PICTURE, PNG, "s", {}, user_id=None)


def _page():
    media_documents._store_page(None, "g", PICTURE, Image.new("RGB", (4, 4)), 2, {"format": "png"}, "s", {}, user_id=None)


def _version():
    media_documents._keep_version(None, "g", PICTURE, PNG, "s", "watermark", {}, "Cat (marked)", {}, user_id=None)


@pytest.fixture(params=[AssetRejected(413, "too big"), ValueError("no uploader")], ids=["rejected", "value"])
def refusing_storage(request, monkeypatch):
    def refuse(**_):
        raise request.param

    monkeypatch.setattr(media, "_storage", lambda *_: SimpleNamespace(create_derivative=refuse))
    return str(request.param)


@pytest.mark.parametrize(
    ("keep", "says"),
    [(_op_copy, "the resize of “Cat” can't be kept"), (_page, "page 2 of “Cat” can't be kept"), (_version, "the watermark of “Cat” can't be kept")],
    ids=["operation", "page", "version"],
)
def test_a_refused_file_fails_the_step_with_the_reason(refusing_storage, keep, says):
    with pytest.raises(AutomationActionError) as failure:
        keep()

    assert str(failure.value) == f"{says}: {refusing_storage}"
