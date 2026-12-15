"""The media step on documents and for privacy: `extract_text` (a PDF's text layer, scanned pages and pictures read by
the vision model), `pages` (PDF pages as pictures), `find_sensitive` and `redact` (faces, plates and personal text
pixelated in a new copy). The vision model is faked; PDFs are written here so their text layer is real."""

# ruff: noqa: F811 — `ws` / `media` are fixtures, not redefinitions
import io
import uuid

import pytest
from PIL import Image

from marvin.services.ai.media import render
from marvin.services.automation.engine import run_automation_now
from marvin.services.automation.recorder import ExecutionRecorder
from tests._workflow_authoring import workspace, ws  # noqa: F401 — fixtures
from tests._workflow_media import _derivatives, _entry, _last_run, _link, _png, _stored, _workflow, media  # noqa: F401
from tests._workflow_media_documents import _bytes_of, _Vision, pdf

needs_browser = pytest.mark.skipif(render.browser_path() is None, reason="no headless Chromium (chromium-headless-shell) here")


@pytest.fixture
def vision(monkeypatch):
    from marvin.services.automation.actions import media as media_step

    fake = _Vision(text="Handwritten: wax the canvas twice.", regions=[{"kind": "face", "box": [0.25, 0.25, 0.25, 0.25]}])
    monkeypatch.setattr(media_step, "vision_handler", lambda session, group_id, kind: (fake, None))
    return fake


def _run(ws, step: dict, **kwargs):
    slug = f"doc-{uuid.uuid4().hex[:6]}"
    row = _workflow(ws, {"trigger": {"type": "manual"}, "actions": [{"id": "s", **step}]}, slug=slug)
    result = run_automation_now(ws.session, ws.gid, row, user_id=ws.uid, recorder=ExecutionRecorder(ws.session, ws.gid), **kwargs)
    run = _last_run(ws, slug)
    return result, (run.actions[0] if run and run.actions else None)


# ── extract_text ─────────────────────────────────────────────────────────────
def test_a_pdfs_text_layer_is_read_page_by_page_without_ai(media, vision):
    doc = _stored(media, "guide", pdf(["Waxing canvas: warm the wax first.", "Let it cure for a week before use."]), mime="application/pdf")

    result, step = _run(media, {"kind": "media", "op": "extract_text", "source": doc.slug})

    out = step.output_snapshot
    assert result["ok"] and (out["page_count"], out["read_with_ai"]) == (2, 0) and vision.calls == []
    assert [p["text"] for p in out["pages"]] == ["Waxing canvas: warm the wax first.", "Let it cure for a week before use."]
    assert out["text"].startswith("[page 1]\nWaxing canvas") and "[page 2]\nLet it cure" in out["text"]


def test_a_scanned_page_is_read_by_the_vision_model(media, vision):
    doc = _stored(media, "notes", pdf(["Typed page with enough words to count.", ""]), mime="application/pdf")

    _, step = _run(media, {"kind": "media", "op": "extract_text", "source": doc.slug})
    _, never = _run(media, {"kind": "media", "op": "extract_text", "source": doc.slug, "ocr": "never"})

    pages = step.output_snapshot["pages"]
    assert [(p["method"], p["text"]) for p in pages] == [
        ("pdf", "Typed page with enough words to count."),
        ("vision", "Handwritten: wax the canvas twice."),
    ]
    assert len(vision.calls) == 1 and Image.open(io.BytesIO(vision.calls[0]["image_bytes"])).width == 1600  # the page, as a picture
    assert never.output_snapshot["pages"][1]["text"] == "" and "ocr: never" in never.output_snapshot["note"]


def test_a_picture_needs_a_vision_model(media, monkeypatch):
    from marvin.services.automation.actions import media as media_step

    monkeypatch.setattr(media_step, "vision_handler", lambda *a: (None, "no AI model that can see images"))
    photo = _stored(media, "whiteboard", _png())

    result, step = _run(media, {"kind": "media", "op": "extract_text", "source": photo.slug})

    assert not result["ok"] and "needs an AI model that can see images" in step.error


def test_a_dry_run_of_extract_text_asks_no_ai(media, vision):
    doc = _stored(media, "guide", pdf(["x" * 40]), mime="application/pdf")
    row = _workflow(media, {"trigger": {"type": "manual"}, "actions": [{"kind": "media", "op": "extract_text", "source": doc.slug}]})
    result = run_automation_now(media.session, media.gid, row, user_id=media.uid, dry_run=True)
    assert result["ok"] and result["plan"][0]["resolved"]["text"] == "‹the text of guide›" and vision.calls == []


# ── pages ────────────────────────────────────────────────────────────────────
def test_pages_become_pictures_made_once_and_attached(media):
    from marvin.db.models.platform.entry_assets import EntryAssets

    article = _entry(media, "Field guide")
    doc = _stored(media, "field-guide", pdf(["Cover", "Tools", "Steps"]), mime="application/pdf")
    _link(media, article, doc, "download")
    step = {"kind": "media", "op": "pages", "source": doc.slug, "count": 2, "width": 600, "attach_as": "preview"}
    definition = {"trigger": {"type": "manual", "inputs": [{"name": "piece", "type": "entry"}]}, "actions": [{"id": "s", **step}]}
    row = _workflow(media, definition)

    for _ in range(2):
        assert run_automation_now(
            media.session, media.gid, row, user_id=media.uid, recorder=ExecutionRecorder(media.session, media.gid), inputs={"piece": article.slug}
        )["ok"]

    made = sorted(_derivatives(media, doc), key=lambda a: a.metadata_json["page"])
    assert [(a.metadata_json["page"], a.width, a.mime_type) for a in made] == [(1, 600, "image/webp"), (2, 600, "image/webp")]
    assert _last_run(media).actions[0].output_snapshot["reused"] is True  # the second run made nothing new
    roles = media.session.query(EntryAssets).filter_by(entry_id=article.id, role="preview").count()
    assert roles == 2


def test_pages_of_a_page_that_isnt_there_fail_plainly(media):
    doc = _stored(media, "short", pdf(["Only page"]), mime="application/pdf")
    result, step = _run(media, {"kind": "media", "op": "pages", "source": doc.slug, "page": 3})
    assert not result["ok"] and "has 1 page, not a page 3" in step.error


# ── find_sensitive / redact ──────────────────────────────────────────────────
def test_find_then_redact_asks_the_model_once_and_blurs_a_copy(media, vision):
    photo = _stored(media, "market", _png((400, 400), color=(250, 250, 250)))
    row = _workflow(
        media,
        {
            "trigger": {"type": "manual"},
            "actions": [
                {"id": "find", "kind": "media", "op": "find_sensitive", "source": photo.slug},
                {
                    "id": "blur",
                    "kind": "media",
                    "op": "redact",
                    "source": photo.slug,
                    "when": {"field": "steps.find.output.count", "op": "gt", "value": 0},
                },
            ],
        },
    )

    assert run_automation_now(media.session, media.gid, row, user_id=media.uid, recorder=ExecutionRecorder(media.session, media.gid))["ok"]

    found, blurred = (a.output_snapshot for a in _last_run(media).actions)
    assert found["count"] == 1 and found["regions"][0]["kind"] == "face" and len(vision.calls) == 1  # redact reused it
    (copy,) = _derivatives(media, photo)
    assert copy.metadata_json["media_op"] == "redact" and blurred["asset"]["id"] == str(copy.id)


def test_redact_takes_boxes_and_makes_nothing_when_there_is_nothing_to_blur(media, vision):
    from marvin.services.automation.actions.media_documents import pixelate

    photo = _stored(media, "street", _png((300, 300)))
    _, nothing = _run(media, {"kind": "media", "op": "redact", "source": photo.slug, "boxes": []})
    assert nothing.output_snapshot == {"source_id": str(photo.id), "count": 0, "regions": []} and _derivatives(media, photo) == []

    detailed = Image.new("RGB", (200, 200), "white")
    for x in range(50, 150):
        for y in range(50, 150):
            detailed.putpixel((x, y), (0, 0, 0) if (x // 2 + y // 2) % 2 else (255, 255, 255))
    buf = io.BytesIO()
    detailed.save(buf, "PNG")
    blurred = Image.open(io.BytesIO(pixelate(buf.getvalue(), [[0.25, 0.25, 0.5, 0.5]]))).convert("L")
    edges = sum(abs(blurred.getpixel((x, 100)) - blurred.getpixel((x + 1, 100))) for x in range(60, 140))
    assert edges < 400 and blurred.getpixel((5, 5)) == 255  # the checkerboard is gone; outside the box is untouched


@pytest.mark.parametrize(
    ("step", "path"),
    [
        ({"kind": "media", "op": "pages", "colors": 3}, "actions[0].media"),
        ({"kind": "media", "op": "extract_text", "ocr": "sometimes"}, "actions[0].ocr"),
        ({"kind": "media", "op": "redact", "find": ["tattoo"]}, "actions[0].find"),
    ],
)
def test_the_validator_names_what_a_document_step_gets_wrong(ws, step, path):
    from marvin.services.automation.authoring import draft_issues

    issues = draft_issues(ws.session, ws.gid, {"trigger": {"type": "manual"}, "actions": [step]})
    assert any(str(i.get("path", "")).startswith(path) for i in issues), issues


def _zip_of(ws, asset) -> dict:
    import zipfile

    with zipfile.ZipFile(io.BytesIO(_bytes_of(ws, asset))) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def test_zip_bundles_entries_with_their_files_and_a_manifest(media):
    import json

    from marvin.db.models.platform.assets import Assets

    lantern, coat = _entry(media, "Brass lantern"), _entry(media, "Chore coat")
    for entry, names in ((lantern, ("lit", "parts")), (coat, ("front",))):
        for name in names:
            _link(media, entry, _stored(media, name, _png()), name)
    gone = _stored(media, "old", _png())
    _link(media, coat, gone, "old")
    gone.trashed_at = gone.created_at  # in the Trash: left out
    loose = _stored(media, "sketch", _png())
    media.session.commit()
    rows = [{"id": str(e.id), "title": e.title, "slug": e.slug, "entry_type": "article"} for e in (lantern, coat)]
    step = {"kind": "media", "op": "zip", "files": [*rows, loose.slug], "name": "Workshop archive"}

    _, first = _run(media, step)
    _, again = _run(media, step)

    archive = media.session.query(Assets).filter_by(id=first.output_snapshot["asset"]["id"]).one()
    files = _zip_of(media, archive)
    folders = {name.split("/")[0] for name in files if "/" in name}
    assert folders == {lantern.slug, coat.slug, "files"} and archive.mime_type == "application/zip" and archive.origin == "generated"
    assert sum(name.endswith(".png") for name in files) == 4  # lit, parts, front, sketch — not the trashed one
    assert json.loads(files[f"{lantern.slug}/entry.json"])["title"] == "Brass lantern"
    manifest = json.loads(files["manifest.json"])
    assert manifest["name"] == "Workshop archive" and len(manifest["files"]) == 4 and {i["kind"] for i in manifest["items"]} == {"entry", "asset"}
    assert again.output_snapshot["reused"] is True and again.output_snapshot["asset"]["id"] == str(archive.id)


def test_a_file_name_cant_climb_out_of_the_archive():
    from marvin.services.automation.actions.media_documents import _safe_name

    assert _safe_name("../../etc/passwd") == "etc-passwd" and _safe_name("..") == "file" and _safe_name("a:b?.png") == "a-b-.png"


# ── a printed render ─────────────────────────────────────────────────────────
@needs_browser
def test_a_paged_template_prints_to_a_multi_page_pdf(media):
    from marvin.db.models.platform.assets import Assets
    from marvin.services.ai.media import documents

    body = "## Tools\n\n- Brass sheet\n- Snips\n\n## Steps\n\n" + "\n".join(f"{n}. Step number {n} of the build." for n in range(1, 120))
    step = {"kind": "media", "op": "render", "template": "guide", "fields": {"title": "Brass lantern", "body": body}}

    result, ran = _run(media, step)

    assert result["ok"], ran.error
    guide = media.session.query(Assets).filter_by(id=ran.output_snapshot["asset"]["id"]).one()
    texts = documents.read(_bytes_of(media, guide))[1]
    assert guide.mime_type == "application/pdf" and len(texts) >= 2 and texts[0].startswith("Brass lantern")


# ── PDFs are read in a process of their own ──────────────────────────────────
def test_a_damaged_pdf_fails_with_a_reason():
    from marvin.services.ai.media import documents

    with pytest.raises(documents.NotADocument, match="not a PDF Marvin can read"):
        documents.read(b"%PDF-1.4\nthis is not really a PDF")
    with pytest.raises(documents.NotADocument):
        documents.render_pages(b"%PDF-1.4 broken", [1])


@pytest.mark.parametrize(
    ("worker", "timeout", "message"),
    [
        ("import time\ntime.sleep(30)\n", 1, "took longer than 1 s"),  # a PDF that hangs the reader
        # One that crashes it (a segfault, the memory cap) — time to die: a CI runner may write a core dump first.
        ("import os\nos.abort()\n", 30, "stopped the reader"),
    ],
)
def test_a_reader_that_hangs_or_crashes_fails_the_read_not_the_server(tmp_path, monkeypatch, worker, timeout, message):
    from types import SimpleNamespace

    from marvin.services.ai.media import documents

    script = tmp_path / "worker.py"
    script.write_text(worker)
    monkeypatch.setattr(documents, "WORKER", script)
    monkeypatch.setattr("marvin.core.config.get_app_settings", lambda: SimpleNamespace(MEDIA_PDF_TIMEOUT_SECONDS=timeout))

    with pytest.raises(documents.NotADocument, match=message):
        documents.read(pdf(["Fine text on this page."]))


def test_reading_and_rendering_go_through_the_separate_reader():
    from marvin.services.ai.media import documents

    total, texts = documents.read(pdf(["First page has words.", "", "Third page too."]))
    assert (total, texts) == (3, ["First page has words.", "", "Third page too."])
    total, pictures = documents.render_pages(pdf(["One", "Two"]), [2, 5], width=300)  # 5 isn't there: left out
    assert total == 2 and list(pictures) == [2] and pictures[2].width == 300


# ── watermark ────────────────────────────────────────────────────────────────
def _brightness(img, box) -> float:
    region = img.convert("L").crop(box)
    return sum(region.getdata()) / (region.width * region.height)


def test_a_watermark_is_a_version_with_the_mark_where_asked(media):
    from marvin.db.models.platform.assets import Assets

    photo = _stored(media, "painting", _png((800, 600), color=(20, 30, 60)))
    step = {"kind": "media", "op": "watermark", "source": photo.slug, "text": "© Grace", "position": "bottom-right", "size": 30}

    _, first = _run(media, step)
    _, again = _run(media, step)

    (marked,) = _derivatives(media, photo)
    assert again.output_snapshot["reused"] is True and first.output_snapshot["asset"]["id"] == str(marked.id)
    picture = Image.open(io.BytesIO(_bytes_of(media, marked)))
    assert picture.size == (800, 600) and marked.metadata_json["media_op"] == "watermark"
    assert _brightness(picture, (560, 520, 790, 590)) > _brightness(picture, (10, 10, 240, 80)) + 10  # the corner, not the rest
    original = Image.open(io.BytesIO(_bytes_of(media, media.session.get(Assets, photo.id))))
    assert _brightness(original, (560, 520, 790, 590)) == pytest.approx(_brightness(original, (10, 10, 240, 80)))  # untouched


def test_a_tiled_watermark_covers_the_picture_and_a_logo_can_be_laid_with_it(media):
    photo = _stored(media, "print", _png((600, 600), color=(20, 30, 60)))
    logo = _stored(media, "logo", _png((120, 40), color=(250, 250, 250)))

    _, tiled = _run(media, {"kind": "media", "op": "watermark", "source": photo.slug, "text": "© Grace", "position": "tiled", "opacity": 80})
    _, with_logo = _run(media, {"kind": "media", "op": "watermark", "source": photo.slug, "logo": logo.slug, "position": "top-left"})

    marked = Image.open(io.BytesIO(_bytes_of(media, media.session.get(type(photo), tiled.output_snapshot["asset"]["id"]))))

    def mark_share(box) -> float:  # the share of a region's pixels that are the mark's light text (the picture is dark)
        region = marked.convert("L").crop(box)
        return sum(1 for v in region.getdata() if v > 120) / (region.width * region.height)

    quarters = [mark_share((x, y, x + 300, y + 300)) for x in (0, 300) for y in (0, 300)]
    assert all(q > 0.01 for q in quarters), quarters  # every quarter carries the mark: it can't be cropped away
    assert with_logo.output_snapshot["asset"]["id"] != tiled.output_snapshot["asset"]["id"]


def test_a_watermark_needs_text_or_a_logo(ws):
    from marvin.services.automation.authoring import draft_issues

    issues = draft_issues(ws.session, ws.gid, {"trigger": {"type": "manual"}, "actions": [{"kind": "media", "op": "watermark", "position": "tiled"}]})
    assert any("needs text or a logo" in i["message"] for i in issues), issues


# ── a failed vision call fails the step (privacy and OCR fail closed) ────────
class _RaisingProvider:
    """A vision-capable provider whose every call raises, like a timeout, a rate limit or a 5xx."""

    supports_vision = True

    def execute_operation(self, *args, **kwargs):
        raise TimeoutError("provider timed out")


@pytest.fixture
def failing_vision(monkeypatch, media):
    """The real vision handler over a provider that raises (the other fixture fakes the handler itself)."""
    from marvin.services.ai.media.capability import VisionModelHandler
    from marvin.services.automation.actions import media as media_step

    monkeypatch.setattr(
        media_step,
        "vision_handler",
        lambda session, group_id, kind: (
            VisionModelHandler(kind, session=session, group_id=group_id, provider=_RaisingProvider(), model="fake"),
            None,
        ),
    )


def test_redact_fails_when_the_vision_call_fails(media, failing_vision, caplog):
    photo = _stored(media, "market", _png((400, 400)))

    with caplog.at_level("ERROR"):
        result, step = _run(media, {"kind": "media", "op": "redact", "source": photo.slug})

    assert not result["ok"] and "provider timed out" in step.error and "blur" in step.error
    assert _derivatives(media, photo) == []  # no copy, so nothing unblurred can pass for blurred
    assert any("vision" in r.getMessage() for r in caplog.records)


def test_find_sensitive_fails_when_the_vision_call_fails(media, failing_vision):
    photo = _stored(media, "market", _png((400, 400)))
    result, step = _run(media, {"kind": "media", "op": "find_sensitive", "source": photo.slug})
    assert not result["ok"] and "provider timed out" in step.error


def test_reading_a_picture_fails_when_the_vision_call_fails(media, failing_vision):
    photo = _stored(media, "sign", _png((300, 300)))
    result, step = _run(media, {"kind": "media", "op": "extract_text", "source": photo.slug})
    assert not result["ok"] and "provider timed out" in step.error


def test_a_scanned_page_that_cannot_be_read_fails_the_step(media, failing_vision):
    doc = _stored(media, "notes", pdf(["Typed page with enough words to count.", ""]), mime="application/pdf")
    result, step = _run(media, {"kind": "media", "op": "extract_text", "source": doc.slug})
    assert not result["ok"] and "provider timed out" in step.error


def test_a_handler_that_answers_nothing_is_not_an_answer_of_none(media, monkeypatch):
    """An integration handler returning `{}` (no `regions` key) is a failed call, unlike an answer of `regions: []`."""
    from marvin.services.automation.actions import media as media_step

    class Silent:
        last_usage = None

        def invoke(self, inputs):
            return {}

    monkeypatch.setattr(media_step, "vision_handler", lambda *a: (Silent(), None))
    photo = _stored(media, "market", _png((400, 400)))
    result, step = _run(media, {"kind": "media", "op": "redact", "source": photo.slug})
    assert not result["ok"] and "no answer" in step.error


def test_a_successful_empty_answer_still_means_nothing_to_blur(media, monkeypatch):
    from marvin.services.automation.actions import media as media_step

    monkeypatch.setattr(media_step, "vision_handler", lambda *a: (_Vision(regions=[]), None))
    photo = _stored(media, "street", _png((300, 300)))
    result, step = _run(media, {"kind": "media", "op": "redact", "source": photo.slug})
    assert result["ok"] and step.output_snapshot["count"] == 0 and _derivatives(media, photo) == []


def test_the_vision_handler_raises_for_privacy_and_ocr_but_stays_best_effort_for_a_subject(ws):
    from marvin.services.ai.media import capability
    from marvin.services.ai.media.capability import VisionCallFailed, VisionModelHandler

    def handler(kind):
        return VisionModelHandler(kind, session=ws.session, group_id=ws.gid, provider=_RaisingProvider(), model="fake")

    inputs = {"image_bytes": _png((20, 20)), "mime_type": "image/png"}
    for kind in (capability.KIND_DETECT_SENSITIVE, capability.KIND_READ_TEXT):
        with pytest.raises(VisionCallFailed, match="provider timed out"):
            handler(kind).invoke(inputs)
    assert handler(capability.KIND_DETECT_SUBJECT).invoke(inputs) == {}  # a subject crop falls back to the centre
