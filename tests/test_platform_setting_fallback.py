"""A failed read of an admin-set platform setting keeps the last value read, instead of quietly reverting."""

from contextlib import contextmanager

from marvin.services import platform_policy


def test_a_failed_read_keeps_the_last_value(monkeypatch):
    @contextmanager
    def broken():
        raise RuntimeError("database is locked")
        yield

    platform_policy.clear_cache()
    monkeypatch.setitem(platform_policy._cache, "security_policy", (-10_000.0, {"SECURITY_LOGIN_IP_MAX_FAILURES": 7}))
    monkeypatch.setattr("marvin.db.db_setup.session_context", broken)
    try:
        assert platform_policy._stored("security_policy") == {"SECURITY_LOGIN_IP_MAX_FAILURES": 7}
    finally:
        platform_policy.clear_cache()
