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
