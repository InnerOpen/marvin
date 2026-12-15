"""Fixtures and helpers that several test modules share, first written for ``test_fresh_install_journey``."""

import os
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PASSWORD = "journey-password-1"


def _env(data_dir: Path, base: Path, **extra: str) -> dict[str, str]:
    """A bare container environment: nothing about a database, no .env (BASE_DIR is empty), DATA_DIR a new directory."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("DB_", "POSTGRES_", "STORAGE_", "BACKUP_", "SECRET", "DEFAULT_"))}
    base.mkdir(exist_ok=True)
    env.update(
        PYTHONPATH=f"{REPO / 'src'}{os.pathsep}{REPO}", BASE_DIR=str(base), PRODUCTION="True", TESTING="False", DATA_DIR=str(data_dir),
        DEFAULT_PASSWORD=PASSWORD, EMBEDDINGS_BUILTIN_ENABLED="False", MEDIA_EMBEDS_FETCH_ENABLED="False", PLUGIN_UPDATE_CHECK="False",
        **extra,
    )  # fmt: skip
    env.pop("TESTING", None)
    return env
