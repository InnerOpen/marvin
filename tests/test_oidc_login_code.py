"""The OIDC redirect carries a single-use code, not the session token (audit B6-14)."""

from datetime import UTC, datetime, timedelta

from marvin.db.models.platform import OidcLoginCodeModel
from marvin.services.security import oidc_login_code


def test_a_code_gives_the_token_once(db_session):
    code = oidc_login_code.issue(db_session, "jwt-1")
    assert code != "jwt-1" and "jwt-1" not in code
    assert oidc_login_code.redeem(db_session, code) == "jwt-1"
    assert oidc_login_code.redeem(db_session, code) is None  # used
    assert db_session.query(OidcLoginCodeModel).count() == 0


def test_a_code_stops_working_after_a_minute(db_session):
    code = oidc_login_code.issue(db_session, "jwt-2")
    db_session.query(OidcLoginCodeModel).update({"expires_at": datetime.now(UTC) - timedelta(seconds=1)})
    db_session.commit()
    assert oidc_login_code.redeem(db_session, code) is None
    assert db_session.query(OidcLoginCodeModel).count() == 0


def test_an_unknown_or_empty_code_gives_nothing(db_session):
    assert oidc_login_code.redeem(db_session, "") is None
    assert oidc_login_code.redeem(db_session, "made-up") is None


def test_only_the_hash_of_the_code_is_stored(db_session):
    code = oidc_login_code.issue(db_session, "jwt-3")
    [row] = db_session.query(OidcLoginCodeModel).all()
    assert row.code_hash != code and len(row.code_hash) == 64
    oidc_login_code.redeem(db_session, code)


def test_issuing_clears_codes_that_expired_unused(db_session):
    oidc_login_code.issue(db_session, "old")
    db_session.query(OidcLoginCodeModel).update({"expires_at": datetime.now(UTC) - timedelta(minutes=5)})
    db_session.commit()
    oidc_login_code.issue(db_session, "new")
    assert [r.token for r in db_session.query(OidcLoginCodeModel).all()] == ["new"]


def test_the_exchange_endpoint_hands_over_the_token_once(client, db_session):
    code = oidc_login_code.issue(db_session, "jwt-4")
    first = client.post("/api/auth/oauth/exchange", json={"code": code})
    assert first.status_code == 200 and first.json() == {"access_token": "jwt-4", "token_type": "bearer"}
    assert client.post("/api/auth/oauth/exchange", json={"code": code}).status_code == 401


def test_the_exchange_endpoint_is_not_in_the_public_api_spec(client):
    assert "/api/auth/oauth/exchange" not in client.get("/openapi.json").json()["paths"]
