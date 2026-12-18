"""What the platform means by "a test file", in one place.

Role locks (the coder may not edit tests, the test writer may edit nothing else) and rework routing
(a review that only asks for tests goes to the test writer) must agree on the same files, or a
colocated `src/todos.test.ts` is read-only to the one role that is supposed to write it.
"""

from __future__ import annotations

from fnmatch import fnmatchcase
from pathlib import PurePosixPath

TEST_FOLDER_NAMES = ("tests", "test", "__tests__")
TEST_FILE_PATTERNS = ("*.test.*", "*.spec.*", "test_*.py", "*_test.py", "*_test.go")


def is_test_file(path: str) -> bool:
    """True when `path` is a test by folder (any depth) or by file name."""
    parts = PurePosixPath(path.strip().removeprefix("./")).parts
    if not parts:
        return False
    in_test_folder = any(folder in TEST_FOLDER_NAMES for folder in parts[:-1])
    return in_test_folder or any(fnmatchcase(parts[-1], pattern) for pattern in TEST_FILE_PATTERNS)


def pathspecs_for_test_files(*, magic: str = "glob") -> list[str]:
    """The same definition as git pathspecs, so a git command can select exactly what is_test_file accepts.

    `magic` is the pathspec magic between the parentheses, e.g. "glob" or "exclude,glob".
    """
    folders = [f"**/{name}/**" for name in TEST_FOLDER_NAMES]
    files = [f"**/{pattern}" for pattern in TEST_FILE_PATTERNS]
    return [f":({magic}){glob}" for glob in (*folders, *files)]
