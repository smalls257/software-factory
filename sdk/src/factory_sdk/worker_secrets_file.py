"""The worker's secrets file: where credential values live, outside every repo and image context.

Created once and never rewritten. The operator owns its contents; a regenerate-
everything `factory init --force` must not wipe a hosted-provider key they typed in.
"""
from __future__ import annotations

import os
from pathlib import Path

from factory_sdk.result import Err, Ok, Result

SECRETS_FILE_NAME = "worker-secrets.env"
_HEADER = (
    "# Worker secrets: NAME=value, one per line. Names match the secret:// references\n"
    "# the registry stores (secret://model_api_key reads MODEL_API_KEY). Never commit this file.\n"
)


def secrets_file_path(home: Path) -> Path:
    return home / ".software-factory" / SECRETS_FILE_NAME


def ensure_secrets_file(home: Path) -> Result[tuple[Path, bool], str]:
    """(path, created). An existing file is left byte-for-byte as it is."""
    path = secrets_file_path(home)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        return Ok((path, _create_if_absent(path)))
    except OSError as exc:
        return Err(f"could not create the worker secrets file {path}: {exc}")


def _create_if_absent(path: Path) -> bool:
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return False
    with os.fdopen(descriptor, "w") as handle:
        handle.write(_HEADER)
    return True


def ensure_secrets_file_noting(home: Path, notes: list[str]) -> Result[Path, str]:
    result = ensure_secrets_file(home)
    if isinstance(result, Err):
        return result
    path, created = result.value
    notes.append(f"{'created' if created else 'kept existing'} worker secrets file {path} "
                 "(add model keys there, never to .env)")
    return Ok(path)


def initialize_secrets_file_only(home: Path | None = None) -> Result[list[str], str]:
    """For a worker host that already has its env files: create only the secrets file; returns the notes."""
    notes: list[str] = []
    path = ensure_secrets_file_noting(home or Path.home(), notes)
    return path if isinstance(path, Err) else Ok(notes)
