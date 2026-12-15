"""Clearing account locks set on ``users.locked_at``. Sign-in throttling replaced that lock and nothing sets it now
(services/security/login_throttle.py); this serves rows locked before."""

from marvin.repos.repository_factory import AllRepositories
from marvin.schemas.user.user import PrivateUser
from marvin.services import BaseService


class UserService(BaseService):
    def __init__(self, repos: AllRepositories) -> None:
        super().__init__()
        self.repos = repos

    def reset_locked_users(self, force: bool = False) -> int:
        """Unlock every user whose lock (SECURITY_USER_LOCKOUT_TIME) has run out, or every locked user with
        ``force``. Returns how many were unlocked."""
        locked = self.repos.users.get_locked_users()
        self.logger.info(f"Found {len(locked)} users with a locked_at timestamp. Checking for reset eligibility.")

        unlocked = 0
        for user in locked:
            if force or (not user.is_locked and user.locked_at is not None):
                try:
                    self.logger.info(f"Unlocking user '{user.username}' (ID: {user.id}). Force: {force}.")
                    self.unlock_user(user)
                    unlocked += 1
                except Exception as e:
                    self.logger.error(f"Failed to unlock user '{user.username}' (ID: {user.id}): {e}", exc_info=True)

        self.logger.info(f"Finished resetting locked users. Total unlocked: {unlocked}.")
        return unlocked

    def unlock_user(self, user: PrivateUser) -> PrivateUser:
        """Clear the user's lock and failed sign-in count."""
        user.locked_at = None
        user.login_attemps = 0
        return self.repos.users.update(user.id, user)
