"""Who a chain of work is for, when that is a person of a site rather than a Marvin user.

An ambient scope (a ``ContextVar``), like the correlation id (services/event_bus_service/correlation.py): whoever starts the work opens
``acting_for(account_id)`` and everything on that call stack (events dispatched, workflow runs and AI runs created) is attributed to that
site account, without every call having to carry it. Read where a record is made, so it is stored even when the work finishes later.

It does not follow a plain ``threading.Thread``: work resumed in a thread opens the scope again from what it stored (the triggering event's
``app_account_id``). Stdlib only, so the database models can use it.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from uuid import UUID

current_app_account: ContextVar[UUID | None] = ContextVar("current_app_account", default=None)


@contextmanager
def acting_for(account_id):
    """Everything inside is attributed to this site account. With ``None`` the scope is left as it is (a cascade keeps its person)."""
    if account_id is None:
        yield current_app_account.get()
        return
    value = account_id if isinstance(account_id, UUID) else UUID(str(account_id))
    token = current_app_account.set(value)
    try:
        yield value
    finally:
        current_app_account.reset(token)


@contextmanager
def without_account():
    """Nothing inside is attributed to a site account. For an event sent about an account that no longer exists: it could not be logged
    against a row that is gone."""
    token = current_app_account.set(None)
    try:
        yield
    finally:
        current_app_account.reset(token)
