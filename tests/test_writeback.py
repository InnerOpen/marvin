"""Unit tests for the AI write-back decision (apply vs stage) by approval_mode × status."""

from unittest.mock import MagicMock

from marvin.services.ai.runs.write_back import write_back


def _operation(writeback):
    op = MagicMock()
    op.writeback = writeback
    op.slug = "generate-summary"
    return op


def _write_back(ctrl, operation, entity_type, entity_id, output, execution_id, mode):
    return write_back(
        session=ctrl.session,
        group_id=ctrl.group_id,
        repos=ctrl.repos,
        operation=operation,
        entity_type=entity_type,
        entity_id=entity_id,
        output_json=output,
        execution_id=execution_id,
        may_change=lambda *_: True,
        approval_mode=lambda: mode,
        emit_entry_updated=ctrl._emit_entry_updated,
        logger=ctrl.logger,
    )


def _call(status, mode, writeback=None, output=None, entity_type="entry"):
    if writeback is None:
        writeback = {"summary": "summary"}
    if output is None:
        output = {"summary": "new summary"}
    ctrl = MagicMock()
    ctrl.group_id = "g1"
    entry = MagicMock()
    entry.status = status
    entry.group_id = "g1"
    entry.id = "e1"
    entry.title = "T"
    ctrl.session.get.return_value = entry
    return _write_back(ctrl, _operation(writeback), entity_type, "e1", output, "exec1", mode)


def test_unsupported_entity_returns_none():
    # entries/assets/resources write back; anything else (e.g. form_submission) does not.
    assert _call("inbox", "allow-automatic-update", entity_type="form_submission") is None


def test_asset_and_resource_write_back():
    # Assets/resources have no published lifecycle to protect → always eligible to apply;
    # suggest-only still stages.
    assert _call("published", "allow-automatic-update", entity_type="asset") == "applied"
    assert _call("published", "allow-draft-update", entity_type="resource") == "applied"
    assert _call("published", "suggest-only", entity_type="resource") == "staged"


def test_empty_writeback_returns_none():
    assert _call("inbox", "allow-automatic-update", writeback={}) is None


def test_suggest_only_stages():
    assert _call("inbox", "suggest-only") == "staged"


def test_draft_update_applies_on_draft():
    assert _call("inbox", "allow-draft-update") == "applied"
    assert _call("draft", "allow-draft-update") == "applied"


def test_draft_update_stages_on_published():
    assert _call("published", "allow-draft-update") == "staged"
    assert _call("archived", "allow-draft-update") == "staged"


def test_automatic_applies_even_on_published():
    assert _call("published", "allow-automatic-update") == "applied"


def test_a_write_back_that_fails_says_so():
    ctrl = MagicMock()
    ctrl.group_id = "g1"
    ctrl.session.get.return_value = MagicMock(status="draft", group_id="g1")
    ctrl.repos.entries.apply_fields.side_effect = ValueError("refused")

    assert _write_back(ctrl, _operation({"summary": "summary"}), "entry", "e1", {"summary": "s"}, "x", "allow-automatic-update") == "failed"
