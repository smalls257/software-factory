import shutil
import sys
from pathlib import Path

import pytest

KIT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT_DIR / "tools"))


@pytest.fixture
def kit_copy(tmp_path: Path) -> Path:
    """A throwaway copy of the real kit sources, so a test can edit them freely."""
    copy = tmp_path / "kit"
    shutil.copytree(KIT_DIR, copy, ignore=shutil.ignore_patterns("import", "tests", "__pycache__", ".pytest_cache"))
    return copy
