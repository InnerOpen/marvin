"""Two things code scanning asked for: an email pattern that cannot be made to backtrack, and tokens stored under a key."""

import time

import pytest
from fastapi import HTTPException

from marvin.core.config import get_app_settings
from marvin.services.app_users import service
from marvin.services.app_users.tokens import hash_token


@pytest.mark.parametrize("email", ["a@b.co", "First.Last@Sub.Example.org", "x+tag@a-b.example.com"])
def test_ordinary_emails_are_accepted(email):
    assert service.normalize_email(email) == email.lower()


@pytest.mark.parametrize("email", ["", "plain", "a@b", "a@b.", "a@.com", "a@b..c", "a b@c.de", "@b.co", "a@@b.co", "a@b@c.de"])
def test_things_that_are_not_emails_are_refused(email):
    with pytest.raises(HTTPException) as e:
        service.normalize_email(email)
    assert e.value.status_code == 422


def test_a_long_run_of_dots_and_bangs_cannot_slow_the_pattern_down():
    attack = ("!@!." + "!." * 200)[:254]  # the shape that made the old pattern's time grow with the square of its length
    started = time.perf_counter()
    for _ in range(200):
        service._EMAIL.match(attack)
    assert time.perf_counter() - started < 0.5


def test_a_token_is_stored_under_the_apps_secret(monkeypatch):
    token = "marvin_ap_example-token"
    first = hash_token(token)
    assert first == hash_token(token) and len(first) == 64 and token not in first
    monkeypatch.setattr(get_app_settings(), "SECRET", "a-different-secret")
    assert hash_token(token) != first  # without the secret, a copy of the table cannot be matched against guesses


def test_a_members_stamp_is_the_salt_of_their_bcrypt_hash_and_carries_none_of_the_digest():
    from types import SimpleNamespace

    import bcrypt

    real = "$2b$12$" + "S" * 22 + "D" * 31  # a bcrypt hash: salt, then digest
    assert service._stamp(SimpleNamespace(password=real)) == "S" * 22
    assert service._stamp(None) is None
    first, second = (bcrypt.hashpw(b"the-same-password", bcrypt.gensalt(4)).decode() for _ in range(2))  # the tests' own hasher is a stand-in
    assert service._stamp(SimpleNamespace(password=first)) != service._stamp(SimpleNamespace(password=second))  # set again: a new stamp
    # any other stored format still notices a change
    assert service._stamp(SimpleNamespace(password="plain-one")) != service._stamp(SimpleNamespace(password="plain-two"))
