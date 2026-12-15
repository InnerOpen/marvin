"""Drain the integration retry queue the way the sweep does, one claim at a time."""

from marvin.services.integrations import errors


def claim_due(session) -> list:
    claimed = []
    while (row := errors.claim_next(session)) is not None:
        claimed.append(row)
    return claimed
