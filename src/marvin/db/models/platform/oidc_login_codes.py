"""A pending OIDC sign-in: a short-lived, single-use code that stands in for the session token in the browser redirect.

After the provider signs a person in, the API redirects the browser to the UI. The session token used to ride in that URL, where
browser history, proxy logs and Referer headers keep it for as long as the token lives. Now the URL carries only a code; the UI
exchanges it server-to-server for the token and the row is deleted. See services/security/oidc_login_code.py.
"""

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, Session, mapped_column

from .. import BaseMixins, SqlAlchemyBase
from .._model_utils.auto_init import auto_init
from .._model_utils.datetime import NaiveDateTime
from .._model_utils.guid import GUID


class OidcLoginCodeModel(SqlAlchemyBase, BaseMixins):
    __tablename__ = "oidc_login_codes"

    id: Mapped[GUID] = mapped_column(GUID, primary_key=True, default=GUID.generate)
    code_hash: Mapped[str] = mapped_column(sa.String(64), nullable=False, unique=True)
    """SHA-256 of the code; the code itself is never stored."""
    token: Mapped[str] = mapped_column(sa.Text, nullable=False)
    """The session token the code redeems for. Gone with the row, within a minute."""
    expires_at: Mapped[datetime] = mapped_column(NaiveDateTime, nullable=False, index=True)

    @auto_init()
    def __init__(self, session: Session, **kwargs) -> None:
        """Initialize via Marvin's auto-init model helper."""
        pass
