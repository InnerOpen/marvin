"""PRODUCTION means the same thing to the settings model and to the code that picks the data directory and the signing key."""

import os
import subprocess
import sys

import pytest

PROBE = """
from marvin.core.config import get_app_settings
settings = get_app_settings()
print(settings.PRODUCTION, settings.SECRET == "ssh-secret-test-key")
"""


@pytest.mark.parametrize("value", ["1", "yes", "on", "true"])
def test_every_spelling_of_production_true_signs_with_the_installs_own_key(tmp_path, value):
    env = {**os.environ, "PRODUCTION": value, "TESTING": "False", "BASE_DIR": str(tmp_path), "DATA_DIR": str(tmp_path / "data")}
    env.pop("SECRETS_DIR", None)

    out = subprocess.run([sys.executable, "-c", PROBE], env=env, cwd=tmp_path, capture_output=True, text=True, timeout=60)

    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.split()[-2:] == ["True", "False"]
    assert (tmp_path / "data" / ".secret").is_file()
