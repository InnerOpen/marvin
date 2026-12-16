"""The published images must not run as root: every runtime stage ends on a numeric non-root USER."""

import re
import shutil
from pathlib import Path

import pytest

DOCKERFILE = Path(__file__).parents[1] / "docker" / "Dockerfile"


def _stages() -> dict[str, dict]:
    """Each stage of the Dockerfile: its base (another stage or an image) and its instructions."""
    stages: dict[str, dict] = {}
    current = None
    for raw in re.sub(r"\\\n", " ", DOCKERFILE.read_text()).splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        keyword, _, rest = line.partition(" ")
        if keyword.upper() == "FROM":
            match = re.match(r"(\S+)(?:\s+AS\s+(\S+))?", rest, re.IGNORECASE)
            current = match.group(2)
            stages[current] = {"base": match.group(1), "steps": []}
        elif current is not None:
            stages[current]["steps"].append((keyword.upper(), rest))
    return stages


def _effective_user(stages: dict[str, dict], name: str) -> str | None:
    """The USER the stage's container starts as: its own last USER, else its base stage's, else root (None)."""
    users = [rest for keyword, rest in stages[name]["steps"] if keyword == "USER"]
    if users:
        return users[-1]
    return _effective_user(stages, stages[name]["base"]) if stages[name]["base"] in stages else None


def test_every_published_runtime_stage_starts_as_a_numeric_non_root_user():
    stages = _stages()
    # The three published targets (.github/workflows/docker.yml): combined, API only, UI only.
    for target in ("production", "backend", "frontend"):
        user = _effective_user(stages, target)
        assert user is not None, f"{target} image runs as root: no USER instruction"
        uid = user.split(":")[0]
        # Numeric, so Kubernetes' runAsNonRoot can verify it, and never 0.
        assert uid.isdigit() and int(uid) != 0, f"{target} image USER is {user!r}, not a numeric non-root UID"


def test_the_data_directory_is_made_writable_before_it_becomes_a_volume():
    steps = _stages()["backend"]["steps"]
    volume = next(i for i, (keyword, _) in enumerate(steps) if keyword == "VOLUME")
    prepared = [i for i, (keyword, rest) in enumerate(steps) if keyword == "RUN" and '"$DATA_DIR"' in rest and "chown" in rest]
    # A new Docker volume copies the image directory's ownership; changes after VOLUME are discarded.
    assert prepared and prepared[0] < volume, "create and chown the data directory before the VOLUME instruction"
    # OpenShift runs an arbitrary UID in group 0: group access must equal the owner's.
    assert "chmod g=u" in steps[prepared[0]][1] and ":0" in steps[prepared[0]][1]


CHART = Path(__file__).parents[1] / "marvin-chart"


def _pod_security_contexts(values_file: str) -> list[dict]:
    """The pod-level securityContext of every workload the chart renders with that overlay."""
    import subprocess

    import yaml

    out = subprocess.run(  # noqa: S603, S607 — fixed argv
        ["helm", "template", "t", str(CHART), "-f", str(CHART / values_file)], capture_output=True, text=True, check=True
    ).stdout
    pods = []
    for doc in yaml.safe_load_all(out):
        if doc and doc.get("kind") in {"Deployment", "StatefulSet", "Job"}:
            pods.append(doc["spec"]["template"]["spec"].get("securityContext") or {})
        elif doc and doc.get("kind") == "CronJob":
            pods.append(doc["spec"]["jobTemplate"]["spec"]["template"]["spec"].get("securityContext") or {})
    return pods


@pytest.mark.skipif(shutil.which("helm") is None, reason="helm not installed")
def test_plain_kubernetes_overlay_hands_the_data_volume_to_the_image_user():
    pods = _pod_security_contexts("values-k8s.yaml")
    assert pods and all(p.get("fsGroup") == 1000 for p in pods)


@pytest.mark.skipif(shutil.which("helm") is None, reason="helm not installed")
@pytest.mark.parametrize("overlay", ["values-iwobble.yaml", "values-dev.yaml", "values-production.yaml"])
def test_openshift_overlays_pin_no_group_or_user(overlay):
    # The restricted SCC assigns the UID and group itself and rejects ones outside the namespace's range.
    pods = _pod_security_contexts(overlay)
    assert pods and all("fsGroup" not in p and "runAsUser" not in p for p in pods)
