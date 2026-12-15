"""The two bundled looks dress one layout: each carries the workspace's name and footer and not its own filename, and a
template file of the operator's own that is a whole page is sent as it is."""

import pytest

from marvin.services.email import email_service
from marvin.services.email.email_service import EmailTemplate

TEMPLATES = email_service.CWD / "templates"
BRAND = {"product_name": "Acme", "footer_text": "From Acme", "accent_color": "#123456"}
EMAIL = EmailTemplate(subject="S", header_text="Hi", message_top="top", button_link="https://example.org", button_text="Go")


@pytest.mark.parametrize(("layout", "page", "text"), [("default.html", "#f4f6f4", "#444444"), ("branded.html", "#0f1117", "#c8ccd8")])
def test_a_look_fills_the_shared_layout_with_its_colours_and_the_brand(layout, page, text):
    out = EMAIL.render_html(TEMPLATES / layout, BRAND)

    assert "Acme" in out and "From Acme" in out and "#123456" in out
    assert f"background-color:{page};" in out and f"color:{text};" in out
    assert layout not in out and "theme" not in out and "color:;" not in out


def test_a_whole_page_template_is_rendered_alone(tmp_path):
    own = tmp_path / "branded.html"
    own.write_text("<html><body>{{ data.header_text }} from {{ data.brand_name }}</body></html>")

    assert EMAIL.render_html(own, BRAND) == "<html><body>Hi from Acme</body></html>"
