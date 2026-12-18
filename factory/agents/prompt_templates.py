"""Sandboxed rendering for agent prompt templates.

Template source arrives from POST /agent-definitions and from synced agent
packs, so it is untrusted code running in the worker (root, Docker socket).
The sandbox refuses underscore attribute traversal such as
``cycler.__init__.__globals__``. Autoescape stays off on purpose: the output
is prompt text, and HTML-escaping it would corrupt quotes and code samples.
"""

from __future__ import annotations

from typing import Any

from jinja2 import BaseLoader, Undefined
from jinja2.sandbox import SandboxedEnvironment

# Undefined renders missing variables as empty string and is falsy in
# conditionals, which is right for optional fields such as retry_message.
_environment = SandboxedEnvironment(loader=BaseLoader(), undefined=Undefined)


def render_prompt_template(source: str, variables: dict[str, Any]) -> str:
    return _environment.from_string(source).render(**variables)
