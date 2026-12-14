"""Both bundled email layouts carry the workspace's name and footer, and not their own filename."""

from pathlib import Path

import pytest
from jinja2 import Template

from marvin.services.email import email_service


@pytest.mark.parametrize("layout", ["default.html", "branded.html"])
def test_a_layout_shows_the_brand_and_not_its_filename(layout):
    source = (Path(email_service.__file__).parent / "templates" / layout).read_text()
    body = source[source.index("<body") :]

    out = Template(body).render(data={"brand_name": "Acme", "brand_footer": "From Acme", "header_text": "Hi"})

    assert "Acme" in out and "From Acme" in out
    assert layout not in out
