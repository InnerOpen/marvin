"""What a workspace's AI settings may hold, whatever way they arrive: a save through the API or a restored bundle."""


class SettingRefused(ValueError):
    """A setting the platform does not take. `status_code` is what the API answers with."""

    def __init__(self, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.status_code = status_code


def workspace_credentials_allowed() -> bool:
    from marvin.core.config import get_app_settings

    return bool(getattr(get_app_settings(), "AI_ALLOW_WORKSPACE_CREDENTIALS", True))


def check_credential_mode(mode: str | None) -> None:
    """Workspaces may be barred from using their own AI credentials (AI_ALLOW_WORKSPACE_CREDENTIALS)."""
    if mode == "workspace" and not workspace_credentials_allowed():
        raise SettingRefused("Workspace-provided AI credentials are disabled by the platform administrator.", 403)


def check_approval_mode(mode: str | None) -> None:
    from marvin.services.ai.approval import APPROVAL_MODES

    if mode not in APPROVAL_MODES:
        raise SettingRefused(f"approval_mode must be one of: {', '.join(APPROVAL_MODES)}.")


def check_provider(slug: str) -> None:
    """Refuse a provider nothing provides (built in, or an AI provider plugin), naming what is installed."""
    from marvin.services.ai.base import AIConfigError
    from marvin.services.ai.registry import provider_class

    try:
        provider_class(slug)
    except AIConfigError as e:
        raise SettingRefused(str(e)) from None
