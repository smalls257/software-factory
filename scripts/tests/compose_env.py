"""Stand-ins for the secrets `factory init` generates, so compose tests can render the file.

The values come from the compose file's own `${NAME:?...}` markers, not from a copy of the
list, so a newly required secret is covered the moment compose requires it.
"""
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
STUB_VALUE = "generated-by-init-stand-in"


def required_variables() -> set[str]:
    return set(re.findall(r"\$\{([A-Z_]+):\?", (REPO / "docker-compose.yml").read_text()))


def required_stub_env() -> dict[str, str]:
    return {name: STUB_VALUE for name in required_variables()}


def env_example_as_init_fills_it() -> str:
    required = required_variables()
    lines = [f"{line.split('=')[0]}={STUB_VALUE}" if line.split("=")[0] in required else line
             for line in (REPO / ".env.example").read_text().splitlines()]
    return "\n".join(lines) + "\n"
