"""Which of a repo's files are source code, and in which languages.

A pure inference from file paths, consumed by gates that measure source (the
quality node). The extension map below is content, not node logic: adding a
language is one entry here, and no measuring node changes. It lists only
languages the quality analysers (lizard per function, multimetric for the
maintainability index) can measure, so "source" here means "measurable
source": a file outside the map is not a skipped measurement, it was never
in scope. Lockfiles, JSON, SVG, Markdown and config fall out by construction.

"Measurable" means BOTH analysers handle the extension in the shipped
versions: lizard declares it (an undeclared extension silently gets lizard's
C-like fallback reader, which is a guess, not a measurement) and pygments has
a lexer for it (multimetric's maintainability index needs one).
tests/test_source_languages.py checks both against the installed tools.

Source in a language this stack writes but no analyser measures is listed
separately. It is not dropped: excluding it would pass code the gate never
judged, so the quality node escalates it as one INFRA cause naming the
language. Shell, SQL, YAML and the like are not listed in either map: they
are outside the gate's declared scope, not code it failed to measure.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

MEASURABLE_EXTENSIONS_BY_LANGUAGE: dict[str, tuple[str, ...]] = {
    "python": (".py",),
    "typescript": (".ts", ".tsx"),
    "javascript": (".js", ".jsx", ".mjs", ".cjs"),
    "csharp": (".cs",),
    "go": (".go",),
    "java": (".java",),
    "kotlin": (".kt", ".kts"),
    "rust": (".rs",),
    "ruby": (".rb",),
    "php": (".php",),
    "swift": (".swift",),
    "scala": (".scala",),
    "c": (".c", ".h"),
    "cpp": (".cpp", ".cc", ".cxx", ".hpp", ".hh"),
    "lua": (".lua",),
}

# lizard declares neither ES-module/CommonJS TypeScript extension and pygments
# lexes neither; lizard does not declare this C++ header extension.
UNMEASURABLE_SOURCE_EXTENSIONS_BY_LANGUAGE: dict[str, tuple[str, ...]] = {
    "typescript": (".mts", ".cts"),
    "cpp": (".hxx",),
}


def _by_extension(extensions_by_language: dict[str, tuple[str, ...]]) -> dict[str, str]:
    return {ext: language for language, exts in extensions_by_language.items() for ext in exts}


_LANGUAGE_BY_EXTENSION = _by_extension(MEASURABLE_EXTENSIONS_BY_LANGUAGE)
_UNMEASURABLE_LANGUAGE_BY_EXTENSION = _by_extension(UNMEASURABLE_SOURCE_EXTENSIONS_BY_LANGUAGE)


@dataclass(frozen=True)
class SourceSelection:
    sources: tuple[str, ...]
    non_source: tuple[str, ...]
    languages: frozenset[str]
    unmeasurable: tuple[str, ...] = ()

    def unmeasurable_by_language(self) -> dict[str, list[str]]:
        """Unmeasurable source grouped by language, extensions sorted."""
        grouped: dict[str, set[str]] = {}
        for path in self.unmeasurable:
            ext = _extension(path)
            grouped.setdefault(_UNMEASURABLE_LANGUAGE_BY_EXTENSION[ext], set()).add(ext)
        return {language: sorted(exts) for language, exts in sorted(grouped.items())}


def select_source_files(paths: list[str]) -> SourceSelection:
    """Split paths into measurable source, unmeasurable source and everything
    else, each in input order."""
    detected = [(path, language_of(path)) for path in paths]
    unmeasurable = tuple(p for p in paths if _extension(p) in _UNMEASURABLE_LANGUAGE_BY_EXTENSION)
    return SourceSelection(
        sources=tuple(path for path, language in detected if language),
        non_source=tuple(p for p, language in detected if not language and p not in unmeasurable),
        languages=frozenset(language for _, language in detected if language),
        unmeasurable=unmeasurable,
    )


def language_of(path: str) -> str | None:
    """The measurable language of a path, or None."""
    return _LANGUAGE_BY_EXTENSION.get(_extension(path))


def _extension(path: str) -> str:
    return os.path.splitext(path)[1].lower()
