"""The standalone compose file runs the production image, which is the API and the admin UI: both have to be reachable."""

from pathlib import Path

import yaml

COMPOSE = Path(__file__).parents[1] / "docker" / "docker-compose.yml"


def test_the_standalone_deployment_publishes_the_admin_ui_and_the_api():
    service = yaml.safe_load(COMPOSE.read_text())["services"]["marvin"]
    published = {port.rsplit(":", 1)[1] for port in service["ports"]}
    env = service["environment"]

    assert published == {"8080", "4322"}
    # The UI listens where the port is published, whatever address it is advertised at; emailed links open the UI.
    assert env["FRONTEND_PORT"] == "4322"
    assert "MARVIN_FRONTEND_PORT:-4322" in env["FRONTEND_URL"] and "MARVIN_FRONTEND_PORT:-4322" in env["BASE_URL"]
    # The UI's server reaches the API inside the container, whatever port the host publishes it on.
    assert env["MARVIN_API_URL"] == "http://localhost:8080" and "MARVIN_PORT:-8080" in env["PUBLIC_MARVIN_API_URL"]


def test_the_data_volume_is_handed_to_the_non_root_app_before_it_starts():
    # The image runs as UID 1000, so a volume an older (root) image filled would be read-only to it; the one-shot init
    # step fixes that, and the app waits for it. Nothing else in the file runs as root.
    services = yaml.safe_load(COMPOSE.read_text())["services"]
    init, app = services["marvin-init"], services["marvin"]

    assert str(init["user"]) == "0" and init["restart"] == "no"
    assert init["image"] == app["image"]
    assert "marvin-data:/app/data" in init["volumes"] and "marvin-data:/app/data" in app["volumes"]
    assert "chown 1000:0" in " ".join(init["entrypoint"])
    assert app["depends_on"]["marvin-init"]["condition"] == "service_completed_successfully"
    assert "user" not in app, "the app takes its non-root user from the image"
