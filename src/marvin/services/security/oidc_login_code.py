"""The code an OIDC sign-in hands the browser instead of the session token.

``issue`` stores the token behind a random code that lives a minute; ``redeem`` returns the token once and deletes the row, so a
code that leaks (history, a log, a Referer header) is worthless after the UI has used it or a minute has passed.
"""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from marvin.db.models.platform import OidcLoginCodeModel

CODE_LIFETIME = timedelta(seconds=60)


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def issue(session: Session, token: str) -> str:
    """Store ``token`` behind a new single-use code and return the code. Also clears codes that expired unused."""
    now = datetime.now(UTC)
    session.query(OidcLoginCodeModel).filter(OidcLoginCodeModel.expires_at < now).delete(synchronize_session=False)
    code = secrets.token_urlsafe(32)
    session.add(OidcLoginCodeModel(session=session, code_hash=_hash(code), token=token, expires_at=now + CODE_LIFETIME))
    session.commit()
    return code


def redeem(session: Session, code: str) -> str | None:
    """The token ``code`` stands for, or None when it is unknown, expired or already used. The row is deleted by the claim itself, so
    two requests with the same code cannot both succeed."""
    if not code:
        return None
    row = session.query(OidcLoginCodeModel).filter(OidcLoginCodeModel.code_hash == _hash(code)).first()
    if row is None:
        return None
    token, expires_at = row.token, row.expires_at
    claimed = session.query(OidcLoginCodeModel).filter(OidcLoginCodeModel.id == row.id).delete(synchronize_session=False)
    session.commit()
    if claimed != 1:
        return None
    if expires_at.replace(tzinfo=UTC) < datetime.now(UTC):
        return None
    return token
