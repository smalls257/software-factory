"""The stored legacy schemas are frozen: each equals the TypeBox schema it was generated from (R11).

The TypeScript definitions were deleted in S14, so the generator cannot be re-run. Each digest below
was taken from a stored schema that was first verified equal to a fresh TypeBox generation, so a
change to a stored file is a change to a published agent version's contract and must be deliberate.
"""

import hashlib
import json
from pathlib import Path

import pytest

STORED = Path(__file__).resolve().parents[1] / "engines" / "legacy_schemas"
FROZEN_DIGESTS = {
    "coder": "4069600822e6f307f5d34ca0a2f128cf58ae76316f2b3ee60259d5cb4e43cc7c",
    "test_writer": "a1e4b157cb1ec23ae47a12222b955acbdf07038d3a86193136a4b81dcf49fd93",
    "reviewer": "79cad952fb3ba44d98e187453f1031fe807b59e996df1a8fcbffe638467164b2",
    "ticket_triager": "e37a891cdaceb8162ed89028a29efdb3cc7f6044b76084ae9336dac600268c28",
}


def _digest(stem: str) -> str:
    canonical = json.dumps(json.loads((STORED / f"{stem}.json").read_text()), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


@pytest.mark.parametrize("stem", FROZEN_DIGESTS)
def test_a_stored_schema_is_the_one_that_matched_its_typebox_source(stem):
    assert _digest(stem) == FROZEN_DIGESTS[stem]


@pytest.mark.parametrize("stem", FROZEN_DIGESTS)
def test_stored_schema_describes_an_object_with_required_fields(stem):
    stored = json.loads((STORED / f"{stem}.json").read_text())
    assert stored["type"] == "object" and stored["required"] and stored["properties"]
