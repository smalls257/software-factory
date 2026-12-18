"""One definition of a test file serves both the role locks (git pathspecs) and rework routing (Python)."""
import subprocess

import pytest

from factory.file_sets import is_test_file, pathspecs_for_test_files

TESTS = ["tests/a.py", "test/a.py", "src/__tests__/a.ts", "pkg/tests/deep/a.py", "src/todos.test.ts",
         "src/todos.spec.tsx", "pkg/test_a.py", "pkg/a_test.py", "pkg/a_test.go", "todos.test.ts", "tests/data.json"]
NOT_TESTS = ["src/todos.ts", "main.py", "src/contest/a.py", "src/latest.py", "docs/testing.md", "src/protests.go"]
SAMPLES = [*TESTS, *NOT_TESTS]


@pytest.mark.parametrize("path", TESTS)
def test_these_are_test_files(path):
    assert is_test_file(path)


@pytest.mark.parametrize("path", NOT_TESTS)
def test_these_are_not(path):
    assert not is_test_file(path)


def test_git_pathspecs_select_exactly_what_the_python_definition_accepts(tmp_path):
    for sample in SAMPLES:
        (tmp_path / sample).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / sample).write_text("")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    listed = subprocess.run(["git", "ls-files", "-z", "--others", "--", *pathspecs_for_test_files()],
                            cwd=tmp_path, capture_output=True, text=True, check=True).stdout
    assert sorted(path for path in listed.split("\0") if path) == sorted(TESTS)
