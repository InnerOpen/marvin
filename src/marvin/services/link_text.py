"""What an entry type's `url` (Link) and `email` fields accept. Both only check; neither changes what is saved."""

from urllib.parse import urlsplit

from email_validator import EmailNotValidError, validate_email

MAX_LINK_LENGTH = 2048
MAX_EMAIL_LENGTH = 254  # the limit mail systems apply to a whole address


def _has_blank_or_control(text: str) -> bool:
    return any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in text)


def link_problem(text: str) -> str | None:
    """Why `text` is not a link a site can use, or None when it is: a web address (http or https, with a host) or a path on the
    site (starts with one `/`, so not `//host`). No spaces, no other scheme (`javascript:` and `data:` are refused)."""
    if not text or len(text) > MAX_LINK_LENGTH or _has_blank_or_control(text):
        return "no spaces, and at most 2,048 characters"
    if text.startswith("/"):
        return "a path starts with one /, not //" if text.startswith("//") else None
    try:
        parts = urlsplit(text)
        host = parts.hostname
    except ValueError:
        return "that is not a valid address"
    if parts.scheme.lower() not in ("http", "https") or not host:
        return "a web address starts with http:// or https:// and has a host name"
    return None


def email_problem(text: str) -> str | None:
    """Why `text` is not an email address (syntax only; nothing is looked up), or None when it is."""
    if not text or len(text) > MAX_EMAIL_LENGTH or _has_blank_or_control(text):
        return "no spaces"
    try:
        validate_email(text, check_deliverability=False)
    except EmailNotValidError as error:
        return str(error)
    return None
