"""`{{SLUG}}` in an integration action's arguments → that workspace secret's value.

The same reference rule integration credentials use, for actions that must hand a secret to the
provider — e.g. Cloudflare Pages' Connect notifications needs the webhook's signing secret to set up
Cloudflare's side — so nobody pastes a secret into a form or a workflow. Only a whole top-level
string value that is exactly a reference is resolved, only from the action's own workspace, and the
resolved value goes to the provider call only (never back into the stored workflow or the response).

A workflow step's arguments also carry text from the run's data (a comment, a form message, a webhook
payload). Whoever wrote that text must not be able to name a secret, so the step marks the references
its author wrote (`mark_authored`) and resolves only those (`marked_only`).
"""

import re

_REFERENCE = re.compile(r"^\{\{\s*([A-Za-z0-9_]+)\s*\}\}$")


class MissingSecretError(ValueError):
    """An argument names a workspace secret that doesn't exist."""


class SecretRef(str):
    """A `{{SLUG}}` as the workflow's author wrote it."""


def mark_authored(authored, filled):
    """`filled` (the arguments after templating), with each reference that `authored` already held marked."""
    if isinstance(filled, dict) and isinstance(authored, dict):
        return {key: mark_authored(authored.get(key), value) for key, value in filled.items()}
    if isinstance(authored, str) and authored == filled and _REFERENCE.match(authored.strip()):
        return SecretRef(filled)
    return filled


def resolved_values(args: dict | None, resolved: dict) -> list[str]:
    """The secret values `resolve_arg_secrets` put into `args`: what to scrub from anything a provider says back."""
    return [value for key, value in resolved.items() if isinstance(value, str) and value != (args or {}).get(key)]


def resolve_arg_secrets(args: dict | None, group_id, *, marked_only: bool = False, keep_unknown: bool = False) -> dict:
    """`args` with each `{{SLUG}}` replaced by the secret. A slug that names none raises MissingSecretError, or with
    `keep_unknown` stays as written (an event placeholder that had no value looks the same)."""
    from marvin.services.secrets.resolver import resolve_secret

    out = dict(args or {})
    for key, value in out.items():
        match = _REFERENCE.match(value.strip()) if isinstance(value, str) else None
        if not match or (marked_only and not isinstance(value, SecretRef)):
            continue
        resolved = resolve_secret(match.group(1), group_id)
        if resolved is None:
            if keep_unknown:
                continue
            raise MissingSecretError(f"argument '{key}' names workspace secret '{match.group(1)}', which doesn't exist")
        out[key] = resolved
    return out
