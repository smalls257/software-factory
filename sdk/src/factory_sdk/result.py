"""Ok | Err for failures a caller is expected to handle.

Why not exceptions: a rejected publish or a malformed `loop@version` is an
ordinary outcome of talking to a server or a human, and an exception lets a
caller forget it exists. A Result forces every call site to say what happens
on the Err branch. Programmer errors and a missing environment still raise.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Generic, TypeVar

T = TypeVar("T")
E = TypeVar("E")


@dataclass(frozen=True)
class Ok(Generic[T]):
    value: T


@dataclass(frozen=True)
class Err(Generic[E]):
    error: E


Result = Ok[T] | Err[E]
