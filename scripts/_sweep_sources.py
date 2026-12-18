"""Where the sweep gets the secret values it hunts for: the worker secrets file, env files and the API keys.

Violation prevented: Paper Tiger. A sweep that hunts only one file's values passes while the others leak.
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

# Too short to be a credential; matching them would flag every response (the keyless placeholder is "local").
MIN_VALUE_LENGTH = 8
MIN_ENV_VALUE_LENGTH = 12
SECRET_NAME_PATTERN = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|SALT", re.IGNORECASE)
PLACEHOLDER_PATTERN = re.compile(r"[xX]+|replace-with.*|local", re.IGNORECASE)
REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ENV_FILES = (REPO_ROOT / ".env", REPO_ROOT / "factory" / ".env")
API_KEY_VARIABLES = ("ORCHESTRATOR_API_KEY", "CONTEXT_SERVICE_API_KEY")


def parse_secrets_file(text: str) -> dict[str, str]:
    secrets: dict[str, str] = {}
    for line in text.splitlines():
        name, separator, value = line.partition("=")
        if separator and not name.lstrip().startswith("#"):
            secrets[name.strip().lower()] = value.strip().strip("'\"")
    return secrets


def is_placeholder(value: str) -> bool:
    return PLACEHOLDER_PATTERN.fullmatch(value) is not None


def read_env_file_secrets(path: Path) -> dict[str, str]:
    label = f"{path.parent.name}/{path.name}"
    parsed = parse_secrets_file(path.read_text())
    return {f"{label}:{name}": value for name, value in parsed.items()
            if SECRET_NAME_PATTERN.search(name) and len(value) >= MIN_ENV_VALUE_LENGTH and not is_placeholder(value)}


def api_key_secrets(env: dict) -> dict[str, str]:
    return {name.lower(): env[name] for name in API_KEY_VARIABLES}


def require_api_keys(env: dict) -> None:
    missing = [name for name in API_KEY_VARIABLES if not env.get(name)]
    if missing:
        raise SystemExit(f"{' and '.join(missing)} must be set: without them every protected route answers 401 "
                         "and the sweep would read nothing")


def collect_secrets(args: argparse.Namespace, env: dict) -> dict[str, str]:
    secrets = parse_secrets_file(args.secrets_file.expanduser().read_text())
    env_files = [path for path in (args.env_file or DEFAULT_ENV_FILES) if path.exists()]
    for path in env_files:
        secrets.update(read_env_file_secrets(path))
    return {**secrets, **api_key_secrets(env)}



def leaked_names(secrets: dict[str, str], body: str) -> list[str]:
    return [name for name, value in secrets.items() if len(value) >= MIN_VALUE_LENGTH and value in body]
