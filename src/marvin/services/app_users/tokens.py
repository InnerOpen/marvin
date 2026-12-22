"""Frontend session tokens: opaque, prefixed ``marvin_ap_``, stored only as a SHA-256 hash.

Opaque on purpose. Marvin's own sign-in (``get_current_user``) accepts any JWT signed with the app secret and loads a user by
its ``sub``, and the publishing API accepts only ``marvin_sk_`` tokens. A token that is neither a JWT nor a ``marvin_tk_`` /
``marvin_sk_`` token is refused by both, so a frontend session cannot reach the admin or workspace API even for a person who
is also a workspace Owner. Not bcrypt: the token is 32 random bytes, and it is checked on every request, so it is stored as an HMAC-SHA256
keyed with the app's secret (a leaked table cannot be checked against guesses without it; rotating the secret ends every session, invitation
and reset link, as it does Marvin's own sign-ins).
"""

import hashlib
import hmac
import secrets

from marvin.core.config import get_app_settings

APP_SESSION_PREFIX = "marvin_ap_"
APP_SESSION_HEADER = "X-App-Session"


def new_session_token() -> str:
    return APP_SESSION_PREFIX + secrets.token_urlsafe(32)


def new_link_token() -> str:
    """A token for an emailed link (invitation, password reset)."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hmac.new(str(get_app_settings().SECRET).encode(), b"app-users-token:" + token.encode(), hashlib.sha256).hexdigest()
