import os
from functools import lru_cache
from pathlib import Path

import dotenv
from pydantic import TypeAdapter

from marvin.core.settings import app_settings_constructor

from .settings import AppDirectories, AppSettings

CWD = Path(__file__).parent
BASE_DIR = Path(os.getenv("BASE_DIR", CWD.parent.parent))
ENV = BASE_DIR.joinpath(".env")
ENV_SECRETS = BASE_DIR.joinpath(".env.secrets")

dotenv.load_dotenv(ENV)


def _flag(name: str) -> bool:
    """A boolean variable, read as ``AppSettings`` reads it (1/yes/on/true ...): the two must never disagree, since this
    one picks the data directory and the signing key. Unset or empty is False."""
    return TypeAdapter(bool).validate_python(os.getenv(name) or False)


PRODUCTION = _flag("PRODUCTION")
TESTING = _flag("TESTING")
DATA_DIR = os.getenv("DATA_DIR")
PLUGIN_DIR = os.getenv("PLUGIN_DIR")
SECRETS_DIR = Path(_secrets_dir) if (_secrets_dir := os.getenv("SECRETS_DIR")) else None


def determine_data_dir() -> Path:
    """Determine the data directory based on the environment."""
    global PRODUCTION, TESTING, BASE_DIR, DATA_DIR

    if TESTING:
        return BASE_DIR.joinpath(DATA_DIR if DATA_DIR else "tests", ".temp")

    if PRODUCTION:
        ## Make sure Path is absoulte
        return Path(DATA_DIR if DATA_DIR else BASE_DIR.joinpath("app", "data"))

    return Path(DATA_DIR if DATA_DIR else BASE_DIR.joinpath("dev", "data"))


def determin_plugin_dir() -> Path:
    """Determine the plugin directory based on the environment."""
    global PRODUCTION, TESTING, BASE_DIR, DATA_DIR

    if TESTING:
        return BASE_DIR.joinpath(DATA_DIR if DATA_DIR else "tests", ".temp")
    if PRODUCTION:
        return Path(DATA_DIR if DATA_DIR else BASE_DIR.joinpath("app", "plugins"))

    return BASE_DIR.joinpath("dev", "plugins")


@lru_cache
def get_app_dirs() -> AppDirectories:
    """Get the application directories."""
    return AppDirectories(determine_data_dir(), determin_plugin_dir())


@lru_cache
def get_app_settings(name: str | None = None) -> AppSettings:
    """Get the application settings."""
    return app_settings_constructor(
        env_file=ENV,
        env_secrets=ENV_SECRETS,
        secrets_dir=SECRETS_DIR,
        production=PRODUCTION,
        data_dir=determine_data_dir(),
    )
