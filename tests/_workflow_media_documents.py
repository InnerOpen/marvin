# ruff: noqa: F811 — `ws` / `media` are fixtures, not redefinitions
"""Fixtures and helpers that several test modules share, first written for ``test_workflow_media_documents``."""

import io

from tests._workflow_authoring import ws  # noqa: F401


def pdf(pages: list[str]) -> bytes:
    """A PDF with one line of Helvetica text per page ("" makes a page with no text layer, like a scan)."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for text in pages:
        stream = f"BT /F1 18 Tf 72 700 Td ({text}) Tj ET".encode() if text else b""
        objects.append(f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream")
        content = len(objects)
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {content} 0 R /Resources << /Font << /F1 3 0 R >> >> >>")
        kids.append(f"{len(objects)} 0 R")
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, offsets = io.BytesIO(), []
    out.write(b"%PDF-1.4\n")
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{number} 0 obj\n".encode() + (body if isinstance(body, bytes) else body.encode()) + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    out.write("".join(f"{o:010d} 00000 n \n" for o in offsets).encode())
    out.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode())
    return out.getvalue()


class _Vision:
    """A vision model that reads every picture the same way, and counts its calls."""

    def __init__(self, text="", regions=()):
        self.answer = {"text": text, "regions": list(regions)}
        self.calls, self.last_usage, self.provider, self.model = [], None, None, "fake"

    def invoke(self, inputs):
        self.calls.append(inputs)
        return self.answer


# ── zip ──────────────────────────────────────────────────────────────────────
def _bytes_of(ws, asset) -> bytes:
    from marvin.repos.all_repositories import get_repositories
    from marvin.services.assets.asset_storage_service import AssetStorageService
    from marvin.services.storage.provider_factory import get_storage_provider

    return AssetStorageService(get_repositories(ws.session, group_id=ws.gid), get_storage_provider()).read_bytes(asset)
