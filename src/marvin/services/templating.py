"""Jinja for text a workspace wrote (email templates, submission titles).

Sandboxed, so a template cannot reach Python. Values from a request or an event are passed to the render, never pasted
into the source, so what they say is never run as a template.

For HTML, every value is escaped. The HTML the template's author wrote stays HTML, also inside an expression
(``{{ lines|join('<br>') }}``). ``|safe`` is the author's way to say a value is HTML.
"""

import re

from jinja2 import Template, nodes
from jinja2.sandbox import SandboxedEnvironment
from markupsafe import Markup, escape

# A string literal in a template that is visibly HTML: it has a tag's brackets or an entity.
_HTML_LITERAL = re.compile(r"[<>]|&#?\w+;")


class _HtmlEnvironment(SandboxedEnvironment):
    def __init__(self) -> None:
        super().__init__(autoescape=True)

    def from_html(self, source: str) -> Template:
        """`from_string`, with the HTML literals in the source marked as HTML."""
        tree = self.parse(source)
        for literal in tree.find_all(nodes.Const):
            if isinstance(literal.value, str) and _HTML_LITERAL.search(literal.value):
                literal.value = Markup(literal.value)
        return self.template_class.from_code(self, self.compile(tree), self.make_globals(None))

    def call(self, context, obj, /, *args, **kwargs):
        # `value.replace("\n", "<br>")`: str.replace returns a plain str, which would escape the author's <br> too.
        # Markup.replace escapes the value first.
        value = getattr(obj, "__self__", None)
        if type(value) is str and obj.__name__ == "replace" and any(isinstance(arg, Markup) for arg in args):
            obj = escape(value).replace
        return super().call(context, obj, *args, **kwargs)


_TEXT = SandboxedEnvironment()
_HTML = _HtmlEnvironment()


def render_workspace_template(source: str, variables: dict, *, html: bool = False) -> str:
    """`source` filled in with `variables`: as plain text, or with `html` as HTML, where values are escaped."""
    template = _HTML.from_html(source) if html else _TEXT.from_string(source)
    return template.render(variables)  # as one mapping: a submitted key such as "self" cannot collide with a keyword
