"""The repo's source set is inferred from its files, and only it is measured.

The quality gate used to hand every changed file to lizard and multimetric:
lockfiles, JSON and SVG produced per-file "not measured" skips that buried
the one skip that mattered (a real source file no tool could read).
"""

from __future__ import annotations

import os
from unittest.mock import patch

import pytest

from factory.source_languages import (
    MEASURABLE_EXTENSIONS_BY_LANGUAGE,
    UNMEASURABLE_SOURCE_EXTENSIONS_BY_LANGUAGE,
    select_source_files,
)
from factory.state import FactoryState

_NON_SOURCE = ["/w/package.json", "/w/logo.svg", "/w/package-lock.json", "/w/yarn.lock",
               "/w/uv.lock", "/w/README.md", "/w/Dockerfile", "/w/data.yaml"]


def test_non_source_files_are_not_selected():
    selection = select_source_files(_NON_SOURCE)
    assert selection.sources == ()
    assert set(selection.non_source) == set(_NON_SOURCE)
    assert selection.languages == frozenset()


def test_source_files_are_selected_with_their_languages():
    selection = select_source_files(["/w/a.py", "/w/b.ts", "/w/c.tsx", "/w/d.cs", "/w/e.json"])
    assert selection.sources == ("/w/a.py", "/w/b.ts", "/w/c.tsx", "/w/d.cs")
    assert selection.non_source == ("/w/e.json",)
    assert selection.languages == frozenset({"python", "typescript", "csharp"})


def test_extension_match_is_case_insensitive():
    assert select_source_files(["/w/Program.CS"]).sources == ("/w/Program.CS",)


def test_no_extension_claims_two_languages():
    seen: dict[str, str] = {}
    for language, extensions in MEASURABLE_EXTENSIONS_BY_LANGUAGE.items():
        for ext in extensions:
            assert ext not in seen, f"{ext} claimed by {seen.get(ext)} and {language}"
            seen[ext] = language


def test_quality_node_measures_only_the_source_set(tmp_path):
    from factory.nodes.check_code_quality import check_code_quality_node

    src = tmp_path / "clean.py"
    src.write_text("def add(a, b):\n    return a + b\n")
    noise = []
    for name, body in (("package.json", "{}\n"), ("logo.svg", "<svg/>\n"),
                       ("package-lock.json", "{}\n"), ("yarn.lock", "# yarn\n")):
        (tmp_path / name).write_text(body)
        noise.append(str(tmp_path / name))

    state = FactoryState(task="t", repo="o/r", workspace=str(tmp_path), branch="b", blueprint="x")
    with patch("factory.nodes.check_code_quality._get_changed_files", return_value=[*noise, str(src)]):
        out = check_code_quality_node(state)

    assert out["quality_passed"] is True
    assert out["quality_results"]["files_skipped"] == 0
    assert out["quality_results"]["summary"] == "All 1 files meet quality standards"


def test_a_change_with_no_source_files_passes_and_says_nothing_was_measured(tmp_path):
    from factory.nodes.check_code_quality import check_code_quality_node
    from factory.nodes.quality_analysis import analyze_files

    measured: list[list[str]] = []

    def recording_analysis(paths, thresholds, _container_id):
        measured.append(list(paths))
        return analyze_files(paths, thresholds)

    lockfile = os.path.join(tmp_path, "package-lock.json")
    state = FactoryState(task="t", repo="o/r", workspace=str(tmp_path), branch="b", blueprint="x")
    with patch("factory.nodes.check_code_quality._get_changed_files", return_value=[lockfile]), \
         patch("factory.nodes.check_code_quality._run_analysis", recording_analysis):
        out = check_code_quality_node(state)

    assert measured == [[]]
    assert out["quality_passed"] is True
    assert out["check_outcome"] == "passed"
    assert "nothing to measure" in out["check_report"]["steps"][0]["summary"]


# ── the measurable map is checked against the shipped analysers ──────────────

def _lizard_declared_extensions() -> set[str]:
    import lizard_languages
    return {f".{ext.lower()}" for reader in lizard_languages.languages() for ext in reader.ext}


def _pygments_lexes(ext: str) -> bool:
    from pygments.lexers import get_lexer_for_filename
    from pygments.util import ClassNotFound
    try:
        get_lexer_for_filename(f"sample{ext}")
    except ClassNotFound:
        return False
    return True


_MEASURABLE = sorted(ext for exts in MEASURABLE_EXTENSIONS_BY_LANGUAGE.values() for ext in exts)
_UNMEASURABLE = sorted(ext for exts in UNMEASURABLE_SOURCE_EXTENSIONS_BY_LANGUAGE.values() for ext in exts)


@pytest.mark.parametrize("ext", _MEASURABLE)
def test_every_measurable_extension_is_declared_by_lizard_and_lexed_for_multimetric(ext):
    """lizard silently falls back to a C-like reader for an extension it does not
    declare (it 'measured' .mts and .hxx), so declaration, not a probe, is the check."""
    assert ext in _lizard_declared_extensions()
    assert _pygments_lexes(ext)


@pytest.mark.parametrize("ext", _MEASURABLE)
def test_multimetric_reports_a_maintainability_index_for_every_measurable_extension(ext, tmp_path):
    from factory.nodes.quality_tools import get_maintainability_index

    sample = tmp_path / f"sample{ext}"
    sample.write_text("x = 1\n")
    assert get_maintainability_index(str(sample)) >= 0


@pytest.mark.parametrize("ext", _UNMEASURABLE)
def test_every_unmeasurable_extension_really_lacks_an_analyser(ext):
    """If this fails, a tool gained support: move the extension to the measurable map."""
    assert ext not in _lizard_declared_extensions() or not _pygments_lexes(ext)


def test_unmeasurable_source_is_selected_apart_with_its_language():
    selection = select_source_files(["/w/a.ts", "/w/b.mts", "/w/c.json"])
    assert selection.sources == ("/w/a.ts",)
    assert selection.unmeasurable == ("/w/b.mts",)
    assert selection.non_source == ("/w/c.json",)


def test_unmeasurable_source_is_one_could_not_run_naming_the_language(tmp_path):
    from factory.nodes.check_code_quality import check_code_quality_node

    measured: list[list[str]] = []

    def recording_analysis(paths, _thresholds, _container_id):
        measured.append(list(paths))
        raise AssertionError("analysis must not run when unmeasurable source changed")

    changed = ["/w/a.py", "/w/x.mts", "/w/y.mts", "/w/z.cts"]
    state = FactoryState(task="t", repo="o/r", workspace=str(tmp_path), branch="b", blueprint="x")
    with patch("factory.nodes.check_code_quality._get_changed_files", return_value=changed), \
         patch("factory.nodes.check_code_quality._run_analysis", recording_analysis):
        out = check_code_quality_node(state)

    assert out["check_outcome"] == "could_not_run"
    reason = out["error"]
    assert "typescript" in reason and ".mts" in reason and ".cts" in reason
    assert "3 source file(s)" in reason
    assert measured == []
