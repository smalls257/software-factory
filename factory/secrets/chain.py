"""The worker's secret store: the first configured source that holds a name wins.

Violation prevented: Distributed Monolith. Each worker owns its own values; nothing here
reaches over the network, so a worker without a name fails its pre-flight instead of borrowing one.
"""
from __future__ import annotations

import logging
import os
from collections.abc import MutableMapping

from factory.result import Err, Ok, Result
from factory.secrets.env_source import EnvSecretSource
from factory.secrets.file_sources import load_directory_source, load_dotenv_source
from factory.secrets.source import SecretSource

logger = logging.getLogger(__name__)
DEFAULT_SECRETS_FILE = "/run/secrets/factory_worker_secrets"
DEFAULT_SECRETS_DIR = "/run/secrets/factory"
_DEFAULT_ORDER = "file,dir,env"
_worker_source: SecretSource | None = None


class ChainedSecretSource:
    def __init__(self, sources: list[SecretSource]) -> None:
        self._sources = sources

    def names(self) -> frozenset[str]:
        return frozenset().union(*(s.names() for s in self._sources))

    def read(self, name: str) -> Result[str]:
        holder = next((s for s in self._sources if name in s.names()), None)
        if holder is None:
            return Err(f"secret {name} is not held by this worker ({self.describe()})")
        return holder.read(name)

    def describe(self) -> str:
        return ",".join(s.describe() for s in self._sources)


def build_worker_secret_source(environ: MutableMapping[str, str]) -> Result[SecretSource]:
    """Loads file, dir, env in FACTORY_SECRET_SOURCES order; the env source consumes `environ`."""
    sources: list[SecretSource] = []
    for kind in (e.strip() for e in environ.get("FACTORY_SECRET_SOURCES", _DEFAULT_ORDER).split(",") if e.strip()):
        match _load(kind, environ):
            case Ok(source):
                sources.extend([] if source is None else [source])
            case Err(error):
                return Err(error)
    chain = ChainedSecretSource(sources)
    logger.info("worker secrets: %d names from %s", len(chain.names()), chain.describe())
    return Ok(chain)


def _load(kind: str, environ: MutableMapping[str, str]) -> Result[SecretSource | None]:
    if kind == "env":
        return Ok(EnvSecretSource.take_from(environ))
    if kind == "file":
        return _load_optional("FACTORY_SECRETS_FILE", DEFAULT_SECRETS_FILE, environ, load_dotenv_source, os.path.isfile)
    if kind == "dir":
        return _load_optional("FACTORY_SECRETS_DIR", DEFAULT_SECRETS_DIR, environ, load_directory_source, os.path.isdir)
    return Err(f"unknown FACTORY_SECRET_SOURCES entry {kind!r}; use file, dir or env")


def _load_optional(var, default, environ, loader, exists) -> Result[SecretSource | None]:
    # A path the operator named must load; the conventional mount point is optional.
    explicit = environ.get(var)
    if explicit is None and not exists(default):
        return Ok(None)
    return loader(explicit or default)


def worker_secret_source() -> SecretSource:
    """The process-wide store, built from os.environ on first use (the worker's main calls it at startup)."""
    global _worker_source
    if _worker_source is None:
        match build_worker_secret_source(os.environ):
            case Ok(source):
                _worker_source = source
            case Err(error):
                raise RuntimeError(error)
    return _worker_source


def set_worker_secret_source(source: SecretSource | None) -> None:
    global _worker_source
    _worker_source = source
