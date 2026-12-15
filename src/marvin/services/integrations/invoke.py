"""The one way Marvin calls a provider action.

Every caller (a workflow step, an event subscription, a scheduled task, an alert route, the social engine and inbox, a media
capability and the Run action button) goes through `run_provider_action`, so the approval rule can't be left out of one of
them. Each keeps its own handling of what comes back: errors, alerts, usage and results differ by caller on purpose.
"""

from .alert_routing import needs_approval


class ApprovalRequiredError(Exception):
    """A person has to approve a run of this action, and nobody has."""


def requires_a_person(provider, key: str) -> bool:
    """Whether `provider`'s action `key` needs a person's approval before it runs (`alert_routing.needs_approval`)."""
    return any(getattr(a, "key", None) == key and needs_approval(a) for a in getattr(provider, "actions", ()) or ())


def run_provider_action(provider, key: str, args: dict, context, *, approved: bool):
    """Run one provider action. `approved` says a person decided this call: they clicked, a run is past an Approval step,
    or a published social rule covers it. Without that an action needing approval is refused (ApprovalRequiredError) and
    nothing is called. The provider's own exceptions come through as raised."""
    if not approved and requires_a_person(provider, key):
        raise ApprovalRequiredError(f"'{key}' needs a person's approval")
    return provider.run_action(key, args, context)


def connection_secret(secret_ref: str | None, group_id) -> str | None:
    """A connection's credential, or None when it has none."""
    from marvin.services.secrets.resolver import resolve_secret

    return resolve_secret(secret_ref, group_id) if secret_ref else None


def action_context(config: dict | None, secret: str | None, *, logger, http=None, **retry):
    """What a provider is given: the connection's config and credential, a logger and the guarded HTTP client. `retry` is
    a resumed call's `resume` and `idempotency_seed`."""
    from marvin.services.integrations import IntegrationContext, build_http

    return IntegrationContext(config=config or {}, secret=secret, logger=logger, http=http or build_http(), **retry)
