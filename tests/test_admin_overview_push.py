"""The Overview's push dot follows the rule sending uses, not only whether the keys are set."""

from datetime import UTC, datetime

from marvin.core.config import get_app_settings
from marvin.services.admin_overview import _health


def test_keys_without_a_usable_subject_show_push_off(db_session, monkeypatch):
    settings = get_app_settings()
    monkeypatch.setattr(settings, "VAPID_PUBLIC_KEY", "public")
    monkeypatch.setattr(settings, "VAPID_PRIVATE_KEY", "private")
    monkeypatch.setattr(settings, "VAPID_SUBJECT", "", raising=False)

    dots = {d.key: d.label for d in _health(db_session, datetime.now(UTC))}

    assert dots["push"] == "Push off"
