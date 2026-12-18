"""A loop naming an unregistered state field is refused at boot, after the kit has already shipped."""
import json
from pathlib import Path

import pytest

from src.seed_catalog import SEED_STATE_FIELDS

LOOPS = sorted((Path(__file__).resolve().parents[3] / "starter-kit" / "loops").glob("*.json"))
REGISTERED = {field["name"] for field in SEED_STATE_FIELDS}


def test_there_are_loops_to_check():
    assert LOOPS


@pytest.mark.parametrize("path", LOOPS, ids=lambda path: path.stem)
def test_every_output_is_a_registered_state_field(path):
    assert set(json.loads(path.read_text()).get("outputs") or []) <= REGISTERED
