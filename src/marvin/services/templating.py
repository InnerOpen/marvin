"""Jinja for text a workspace wrote (email templates, submission titles).

Sandboxed, so a template cannot reach Python. Values from a request or an event are passed to the render, never pasted
into the source, so what they say is never run as a template.
"""

from jinja2.sandbox import SandboxedEnvironment

_ENVIRONMENT = SandboxedEnvironment()


def render_workspace_template(source: str, variables: dict) -> str:
    return _ENVIRONMENT.from_string(source).render(**variables)
