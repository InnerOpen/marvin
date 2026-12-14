"""Public form values are only read as an email address when they are short enough to be one."""

from marvin.services.security.submission_protection import find_submitted_email, looks_like_email


def test_an_ordinary_address_is_still_found():
    assert find_submitted_email({"message": "hi", "contact": " Ada@Example.com "}) == "ada@example.com"


def test_an_overlong_value_is_not_an_address():
    value = "a@" + "b" * 300 + ".com"
    assert not looks_like_email(value)
    assert find_submitted_email({"email": value}) is None
