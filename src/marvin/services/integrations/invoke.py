"""The one way Marvin calls a provider action.

Every caller (a workflow step, an event subscription, a scheduled task, an alert route, the social engine and inbox, a media
capability and the Run action button) goes through `run_provider_action`, so the approval rule can't be left out of one of
them. Each keeps its own handling of what comes back: errors, alerts, usage and results differ by caller on purpose.
"""

from .alert_routing import MESSAGE_CAPABILITY, needs_approval
from .notification_urls import check_credential


class ApprovalRequiredError(Exception):
    """A person has to approve a run of this action, and nobody has."""


class DeliveryRefusedError(Exception):
    """A message action ran but reported that the message was not delivered (`sent: false`)."""


def raise_if_refused(provider, key: str, result) -> None:
    """For a caller that has nobody reading the action's output (an alert route, an event subscription): an action that sends
    a message and reports `sent: false` (Apprise does this, rather than raising, when a service rejects the message) did not
    deliver, so it must not be recorded as sent. Only a message action: elsewhere `sent: false` is ordinary (a draft, a dry run)."""
    if not (isinstance(result, dict) and result.get("sent") is False):
        return
    action = next((a for a in getattr(provider, "actions", ()) or () if getattr(a, "key", None) == key), None)
    if getattr(provider, "category", None) == MESSAGE_CAPABILITY or getattr(action, "capability", None) == MESSAGE_CAPABILITY:
        raise DeliveryRefusedError(
            f"{getattr(provider, 'name', None) or getattr(provider, 'slug', 'The provider')} did not deliver the message to every service"
        )


def requires_a_person(provider, key: str) -> bool:
    """Whether `provider`'s action `key` needs a person's approval before it runs (`alert_routing.needs_approval`)."""
    return any(getattr(a, "key", None) == key and needs_approval(a) for a in getattr(provider, "actions", ()) or ())


def run_provider_action(provider, key: str, args: dict, context, *, approved: bool):
    """Run one provider action. `approved` says a person decided this call: they clicked, a run is past an Approval step,
    or a published social rule covers it. Without that an action needing approval is refused (ApprovalRequiredError) and
    nothing is called. A provider whose credential is notification URLs (Apprise, which sends through its own HTTP stack and not
    the guarded client) is refused when a URL would reach a non-public host (UnsafeNotificationUrlError). The provider's own
    exceptions come through as raised."""
    if not approved and requires_a_person(provider, key):
        raise ApprovalRequiredError(f"'{key}' needs a person's approval")
    check_credential(getattr(provider, "slug", None), getattr(context, "secret", None))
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
