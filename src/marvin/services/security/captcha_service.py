"""CAPTCHA verification service."""

import logging

import httpx

logger = logging.getLogger(__name__)

_reported: set[tuple[str, str]] = set()
"""(provider, reason) pairs already logged, so a provider that is down or a wrong secret warns once, not on every submission."""

_CONFIG_ERRORS = frozenset({"missing-input-secret", "invalid-input-secret", "bad-request", "internal-error"})
"""Provider error codes that point at the setup (or the provider), not at a visitor's bad token (a wrong or missing
secret key). A rejected token (``invalid-input-response``, ``timeout-or-duplicate``) is ordinary bot or retry traffic."""


def _report(provider: str, reason: str) -> None:
    provider = "hcaptcha" if provider == "hcaptcha" else "turnstile"  # the two the service knows, never a configured string
    if (provider, reason) not in _reported:
        _reported.add((provider, reason))
        logger.warning("CAPTCHA verification with %s failed (%s): form submissions are being rejected", provider, reason)


class CaptchaService:
    """Service for verifying CAPTCHA tokens."""

    HCAPTCHA_VERIFY_URL = "https://hcaptcha.com/siteverify"
    TURNSTILE_VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"

    async def verify(self, token: str | None, provider: str = "hcaptcha", secret_key: str | None = None) -> bool:
        """Verify CAPTCHA token with provider.

        Fails closed: anything that stops the provider from saying "yes" (no secret, an error status, a timeout, a
        wrong secret key) rejects the submission, and says why in the log (once per provider and reason).

        Args:
            token: CAPTCHA response token from frontend
            provider: CAPTCHA provider (hcaptcha | turnstile)
            secret_key: Provider secret key

        Returns:
            True if verification succeeds, False otherwise
        """
        if not token:
            return False

        key = secret_key
        if not key:
            _report(provider, "no secret key is configured")
            return False

        # Select verification URL
        verify_url = self.HCAPTCHA_VERIFY_URL if provider == "hcaptcha" else self.TURNSTILE_VERIFY_URL

        # Verify with provider
        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    verify_url,
                    data={
                        "secret": key,
                        "response": token,
                    },
                    timeout=10.0,
                )

                if response.status_code != 200:
                    _report(provider, f"the provider answered HTTP {response.status_code}")
                    return False

                result = response.json()
                if result.get("success", False):
                    return True
                setup = sorted(_CONFIG_ERRORS & set(result.get("error-codes") or []))
                if setup:
                    _report(provider, f"the provider reported {', '.join(setup)}: check the secret key")
                return False

        except Exception as e:
            # Network error, timeout or an unreadable answer: fail closed (reject the submission), and say why.
            _report(provider, f"{type(e).__name__} reaching the provider")
            return False
