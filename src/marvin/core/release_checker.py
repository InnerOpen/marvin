"""
This module provides functionality to check for the latest release of a GitHub repository.

It uses the GitHub API to fetch release information and caches the result to avoid
excessive API calls. The cache is reset periodically to ensure the information
stays up-to-date.
"""

import logging
from datetime import UTC, datetime, timedelta
from functools import lru_cache

import requests

logger = logging.getLogger(__name__)

_LAST_RESET: datetime | None = None


@lru_cache(maxsize=1)
def get_latest_github_release(url: str) -> str | None:
    """
    Gets the latest release from GitHub.

    Returns:
        str | None: The latest release tag name from GitHub, or None when it could not be read (logged).
        None is cached like a release is, so an install that is offline asks once per reset window, not on every call.
    """
    try:
        response = requests.get(
            url,
            headers={
                "User-Agent": "marvin-cms/release-checker",
                "Accept": "application/vnd.github.v3+json",
            },
            timeout=5,
        )
        response.raise_for_status()
        data = response.json()
        # Support both /releases/latest ({"tag_name": ...}) and /tags ([{"name": ...}, ...])
        if isinstance(data, list):
            return data[0]["name"] if data else "no releases"
        return data["tag_name"]
    except requests.RequestException:
        logger.warning("release check: could not fetch %s; the latest version is unknown", url, exc_info=True)
    except (KeyError, IndexError, TypeError, ValueError):
        logger.warning("release check: %s answered in a shape that is not a release; the latest version is unknown", url, exc_info=True)
    except Exception:
        logger.exception("release check: unexpected failure reading %s; the latest version is unknown", url)
    return None


def get_latest_version(url: str) -> str | None:
    """
    Gets the latest release version.

    Returns:
        str | None: The latest release version, or None when it is unknown (offline, or an answer that is not a release).
    """
    MAX_DAYS_OLD = 1  # reset cache after 1 day

    global _LAST_RESET

    now = datetime.now(UTC)

    if not _LAST_RESET or now - _LAST_RESET > timedelta(days=MAX_DAYS_OLD):
        _LAST_RESET = now
        get_latest_github_release.cache_clear()

    return get_latest_github_release(url)
