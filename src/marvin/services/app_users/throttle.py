"""Throttling for site sign-in, kept apart from the admin's.

Counted per workspace and email, and per workspace and client IP, in the same ``auth_throttles`` table under its own scopes, so a
flood of wrong passwords on a site never locks anyone out of the Marvin admin (whose counts are ``login:*``), and one site never
locks another. Refusals come before any password is hashed.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from marvin.db.models.platform.auth_throttles import AuthThrottleModel
from marvin.services.platform_policy import security
from marvin.services.security.client_info import UNKNOWN_IP
from marvin.services.security.login_throttle import Throttled

ACCOUNT, IP, RESET, RESET_IP = "app:account", "app:ip", "app:reset", "app:reset-ip"
_RESET_WINDOW = timedelta(hours=1)


def _key(workspace_id: object, name: str) -> str:
    return f"{workspace_id}:{name.strip().lower()}"[:320]


class AppThrottle:
    def __init__(self, session: Session, workspace_id: object) -> None:
        self.session = session
        self.workspace_id = workspace_id

    def check(self, email: str, ip: str) -> None:
        """Raise Throttled when this email or this IP is being refused on this site right now."""
        now = datetime.now(UTC)
        rows = [self._row(ACCOUNT, _key(self.workspace_id, email))]
        if ip != UNKNOWN_IP:
            rows.append(self._row(IP, _key(self.workspace_id, ip)))
        waits = [(r.locked_until - now).total_seconds() for r in rows if r is not None and r.locked_until is not None and r.locked_until > now]
        if waits:
            raise Throttled(retry_after=math.ceil(max(waits)))

    def failed(self, email: str, ip: str) -> bool:
        """Count a wrong password. True when this one started a lock on the email (the first, and the longer one a while later)."""
        started = self._fail(ACCOUNT, _key(self.workspace_id, email), security("SECURITY_MAX_LOGIN_ATTEMPTS"))
        if ip != UNKNOWN_IP:
            self._fail(IP, _key(self.workspace_id, ip), security("SECURITY_LOGIN_IP_MAX_FAILURES"))
        self.session.commit()
        return started

    def succeeded(self, email: str) -> None:
        self.session.query(AuthThrottleModel).filter_by(scope=ACCOUNT, key=_key(self.workspace_id, email)).delete()
        self.session.commit()

    def allow_reset(self, email: str, ip: str) -> bool:
        """Count one reset request; False once this email or this IP is over its hourly cap on this site."""
        email_ok = self._within(RESET, _key(self.workspace_id, email), security("SECURITY_PASSWORD_RESET_MAX_PER_HOUR"))
        ip_ok = ip == UNKNOWN_IP or self._within(RESET_IP, _key(self.workspace_id, ip), security("SECURITY_PASSWORD_RESET_IP_MAX_PER_HOUR"))
        self.session.commit()
        return email_ok and ip_ok

    def _fail(self, scope: str, key: str, limit: int) -> bool:
        now = datetime.now(UTC)
        row = self._row(scope, key) or self._new(scope, key, now)
        if row.window_start < now - timedelta(hours=security("SECURITY_LOGIN_FAILURE_WINDOW_HOURS")):
            row.count, row.window_start, row.locked_until = 0, now, None
        row.count += 1
        if row.count >= limit:
            long = row.count >= 2 * limit
            minutes = security("SECURITY_LOGIN_LONG_LOCKOUT_MINUTES") if long else security("SECURITY_LOGIN_LOCKOUT_MINUTES")
            row.locked_until = now + timedelta(minutes=minutes)
            return row.count in (limit, 2 * limit)
        return False

    def _within(self, scope: str, key: str, limit: int) -> bool:
        now = datetime.now(UTC)
        row = self._row(scope, key) or self._new(scope, key, now)
        if row.window_start < now - _RESET_WINDOW:
            row.count, row.window_start = 0, now
        row.count += 1
        return row.count <= limit

    def _row(self, scope: str, key: str) -> AuthThrottleModel | None:
        return self.session.query(AuthThrottleModel).filter_by(scope=scope, key=key).one_or_none()

    def _new(self, scope: str, key: str, now: datetime) -> AuthThrottleModel:
        row = AuthThrottleModel(session=self.session, scope=scope, key=key, count=0, window_start=now)
        try:
            with self.session.begin_nested():  # a savepoint: losing the race undoes only this row
                self.session.add(row)
        except IntegrityError:  # another request created it a moment ago
            return self._row(scope, key)
        return row
