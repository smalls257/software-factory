"""An in-memory SecretSource. File, directory and env sources differ only in how they are loaded."""
from __future__ import annotations

from collections.abc import Mapping

from factory.result import Err, Ok, Result


class MappingSecretSource:
    def __init__(self, values: Mapping[str, str], *, kind: str, origin: str = "") -> None:
        self._values = {name.lower(): value for name, value in values.items()}
        self._kind = kind
        self._origin = origin or kind

    def names(self) -> frozenset[str]:
        return frozenset(self._values)

    def read(self, name: str) -> Result[str]:
        if name not in self._values:
            return Err(f"secret {name} is not in the worker's {self._kind} source ({self._origin})")
        return Ok(self._values[name])

    def describe(self) -> str:
        return self._kind
