"""File-backed worker secret sources.

Violation prevented: Silent Fallback. An unreadable file is an Err naming the path; returning an
empty source would turn a broken mount into "every secret is missing" with no hint why.
"""
from __future__ import annotations

from pathlib import Path

from factory.result import Err, Ok, Result
from factory.secrets.mapping_source import MappingSecretSource
from factory.secrets.reference import SECRET_NAME


def load_dotenv_source(path: str) -> Result[MappingSecretSource]:
    """KEY=value lines; `#` comments, a leading `export ` and one pair of quotes are tolerated."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        return Err(f"worker secrets file {path} is not readable: {type(exc).__name__}")
    values = dict(_dotenv_pairs(text))
    return Ok(MappingSecretSource(values, kind="file", origin=path))


def load_directory_source(directory: str) -> Result[MappingSecretSource]:
    """One file per secret, named by the secret; a trailing newline is not part of the value."""
    try:
        files = [p for p in Path(directory).iterdir() if p.is_file() and SECRET_NAME.match(p.name)]
        values = {p.name: p.read_text(encoding="utf-8").rstrip("\r\n") for p in files}
    except OSError as exc:
        return Err(f"worker secrets directory {directory} is not readable: {type(exc).__name__}")
    return Ok(MappingSecretSource(values, kind="dir", origin=directory))


def _dotenv_pairs(text: str):
    for line in text.splitlines():
        stripped = line.strip().removeprefix("export ").strip()
        key, sep, value = stripped.partition("=")
        if stripped.startswith("#") or not sep or not SECRET_NAME.match(key.strip()):
            continue
        yield key.strip(), _unquoted(value.strip())


def _unquoted(value: str) -> str:
    quoted = len(value) >= 2 and value[0] == value[-1] and value[0] in "'\""
    return value[1:-1] if quoted else value
