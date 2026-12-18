"""Secrets delivered as FACTORY_SECRET_<NAME> environment variables.

Violation prevented: Infected Core. The values are popped out of os.environ at startup, so no
subprocess the worker spawns (a sandbox build, a shell node) inherits them by accident.
"""
from __future__ import annotations

from collections.abc import MutableMapping

from factory.secrets.mapping_source import MappingSecretSource
from factory.secrets.reference import SECRET_NAME

ENV_SECRET_PREFIX = "FACTORY_SECRET_"


class EnvSecretSource(MappingSecretSource):
    @classmethod
    def take_from(cls, environ: MutableMapping[str, str]) -> "EnvSecretSource":
        taken = {k: environ.pop(k) for k in _secret_keys(environ)}
        return cls({k.removeprefix(ENV_SECRET_PREFIX): v for k, v in taken.items()}, kind="env")


def _secret_keys(environ: MutableMapping[str, str]) -> list[str]:
    # FACTORY_SECRETS_FILE and FACTORY_SECRET_SOURCES start with the prefix's stem but not the prefix.
    return [k for k in environ if k.startswith(ENV_SECRET_PREFIX) and SECRET_NAME.match(k[len(ENV_SECRET_PREFIX):])
            and k != "FACTORY_SECRET_SOURCES"]
