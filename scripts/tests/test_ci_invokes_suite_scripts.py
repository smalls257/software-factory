"""Every test-running CI step must invoke a scripts/suites/ script.

Violation prevented: the context-service job died at collection with
ModuleNotFoundError because CI's invocation shape (working-directory:
context-service) differed from the shape every local run used (repo root).
The defect is not "CI was wrong" — it is that two copies of the invocation
existed at all. One canonical copy makes the drift structurally impossible
rather than merely detectable.

Binds to identity (the script path) and to the ABSENCE of a raw runner, not
to counts or to the step's name.
"""
import re
from pathlib import Path

import pytest
import yaml  # hard import, deliberate: see _jobs() below

REPO_ROOT = Path(__file__).resolve().parents[2]
CI_YAML = REPO_ROOT / ".github" / "workflows" / "ci.yml"
SUITES_DIR = REPO_ROOT / "scripts" / "suites"

# job id -> the suite script that job's test step must call.
# Job ids are read from the parsed YAML, so a renamed job fails loudly here
# rather than silently dropping its coverage.
TEST_JOBS = {
    "factory-tests": ("factory.sh", "sdk.sh"),
    "context-service-tests": ("context-service.sh",),
    "orchestrator-tests": ("orchestrator-unit.sh",),
    "checker-tests": ("guardrails.sh",),
}

RAW_RUNNERS = ("pytest", "dotnet test")

# Dependency-install lines (e.g. `pip install pytest`) legitimately contain a
# runner's name as an install target, not as an invocation. Excluding only
# this specific shape — rather than the word anywhere in the block — keeps
# the check bound to "is the runner being executed", not to free text a
# comment or install line could satisfy.
_INSTALL_LINE = re.compile(r"^\s*(python -m )?pip install\b")

# Shell chaining operators that can pack a real runner invocation onto the
# same line as an install. `re.match` only anchors at line-START, so a line
# like `pip install foo && pytest ...` matches _INSTALL_LINE as a whole and
# the entire line — including the runner after `&&` — would be dropped
# unseen. Splitting per segment first means the install segment removes only
# itself; the runner segment is still checked.
#
# This split is quote-naive: it has no notion of a string literal, so it
# would also split inside `| tee` (a real pipe, correctly split) and inside
# `dotnet --filter "A|B|C"` (a `|` INSIDE a quoted argument, which this
# regex cannot tell apart from a shell pipe and would incorrectly split).
# The real-pipe shape is already exercised today: checker-tests (a TEST_JOBS
# member, run: `guardrails.sh -v | tee test-output.log`, ci.yml) is segmented
# by this file every run and splits correctly. The quoted-pipe shape lives in
# orchestrator-temporal-workflow-tests' `--filter "A|B|...|Z"` (ci.yml:177)
# and orchestrator-integration-tests also carries a `| tee` pipe of its own
# — but NEITHER job is in TEST_JOBS, so the incorrect split on a quoted `|`
# is unexercised. Adding either job to TEST_JOBS requires fixing this
# splitter to be quote-aware in the SAME change — do not add the job first
# and treat the false-split as a follow-up.
_SEGMENT_SPLIT = re.compile(r"&&|;|\|")

# Shell comments, stripped before segmenting. Without this, a `run:` block's
# own commentary — e.g. "pytest exits 0 on an all-skipped run" — reads as a
# raw-runner invocation once the exemption below moved to segment
# granularity, which would just trade one false positive for another.
#
# This is quote-naive the same way _SEGMENT_SPLIT is, but in the opposite
# direction: a `#` inside a quoted string would truncate the line here,
# silently dropping everything after it — including a real runner
# invocation chained after that `#` — which is a false NEGATIVE (the check
# narrows instead of over-firing). No line in any TEST_JOBS block contains a
# quoted `#` today, so this direction is likewise unexercised.
_COMMENT = re.compile(r"#.*$")


def _non_install_segments(block: str) -> str:
    kept_segments = []
    for line in block.splitlines():
        stripped = _COMMENT.sub("", line)
        for segment in _SEGMENT_SPLIT.split(stripped):
            if not _INSTALL_LINE.match(segment):
                kept_segments.append(segment)
    return "\n".join(kept_segments)


def _raw_runner_candidate_segments(block: str) -> list[str]:
    """Segments of `block` that are neither an install line nor themselves a
    scripts/suites/ call. A block calling a suite script may ALSO contain a
    stray raw runner elsewhere in the same block (e.g. appended to an
    already-multi-line step) — the exemption must be per-segment, not
    per-block, or that stray invocation is invisible.
    """
    return [
        segment for segment in _non_install_segments(block).splitlines()
        if "scripts/suites/" not in segment
    ]


def _jobs() -> dict:
    # Do NOT change this back to pytest.importorskip("yaml"). This whole file
    # exists to close FM4 (vacuous green): a checker that cannot see its
    # subject must FAIL, not print OK. importorskip on a missing PyYAML would
    # make every test in this file silently skip in exactly the CI job
    # (checker-tests) that installs neither yaml nor a superset that carries
    # it — collection must ERROR loudly instead. Install pyyaml in the job
    # that runs this file rather than resurrecting the skip.
    parsed = yaml.safe_load(CI_YAML.read_text())
    assert parsed and "jobs" in parsed, f"{CI_YAML} has no jobs block"
    return parsed["jobs"]


def _run_blocks(job: dict) -> list[str]:
    return [step["run"] for step in job.get("steps", []) if "run" in step]


@pytest.mark.parametrize("job_id", sorted(TEST_JOBS))
def test_job_exists(job_id: str):
    jobs = _jobs()
    assert job_id in jobs, (
        f"ci.yml has no job {job_id!r}. If it was renamed, update TEST_JOBS — "
        f"a job this checker cannot find is a job it silently stopped covering."
    )


@pytest.mark.parametrize("job_id", sorted(TEST_JOBS))
def test_job_invokes_its_suite_scripts(job_id: str):
    job = _jobs()[job_id]
    joined = "\n".join(_run_blocks(job))
    for script in TEST_JOBS[job_id]:
        assert f"scripts/suites/{script}" in joined, (
            f"job {job_id!r} does not call scripts/suites/{script}. Test "
            f"invocations live in exactly one place so CI and humans cannot drift."
        )


@pytest.mark.parametrize("job_id", sorted(TEST_JOBS))
def test_job_has_no_raw_runner_invocation(job_id: str):
    """A suite script call plus a stray raw `pytest` is drift wearing a fix's hat."""
    job = _jobs()[job_id]
    for block in _run_blocks(job):
        for segment in _raw_runner_candidate_segments(block):
            for runner in RAW_RUNNERS:
                assert runner not in segment, (
                    f"job {job_id!r} has a raw {runner!r} invocation outside a suite "
                    f"script:\n{block}\nMove it into scripts/suites/."
                )


def test_raw_runner_survives_in_a_block_that_also_calls_a_suite_script():
    """Regression for a block-granularity exemption: the checker used to
    `continue` the entire run: block as soon as it saw scripts/suites/
    ANYWHERE in it, so a raw runner appended to the same block as a suite
    call went undetected. checker-tests's own step is already a 20-line
    block — this is the shape a future edit lands in. The exemption must be
    per-segment.
    """
    block = (
        "./scripts/suites/factory.sh\n"
        "pytest factory/tests/test_something.py\n"
    )
    segments = _raw_runner_candidate_segments(block)
    assert any("pytest" in segment for segment in segments), (
        "a raw pytest invocation in the same block as a suite-script call "
        "must still surface as a candidate offender"
    )


def test_comment_mentioning_a_runner_name_is_not_a_false_positive():
    """Moving the exemption to segment granularity must not resurrect the
    false positive _non_install_segments' comment-stripping already fixed
    for install lines: a comment merely mentioning a runner's name (e.g.
    "pytest exits 0 on an all-skipped run") is not an invocation.
    """
    block = (
        "./scripts/suites/guardrails.sh\n"
        "# pytest exits 0 on an all-skipped run, so check explicitly\n"
    )
    segments = _raw_runner_candidate_segments(block)
    assert not any("pytest" in segment for segment in segments), (
        f"a comment mentioning 'pytest' was treated as a raw invocation: {segments}"
    )


def test_install_segment_exclusion_does_not_hide_chained_runner():
    """Regression test for a Silent Fallback in the checker itself: because
    _INSTALL_LINE only anchors at line-start, a compound line such as
    `pip install X && <runner> ...` used to match as a whole line and get
    dropped entirely, so the chained runner segment was never
    substring-checked. Bound to RAW_RUNNERS (the checker's own identity of
    what a "raw runner" is), not to a literal example string, so this stays
    a regression test even if RAW_RUNNERS grows.
    """
    for runner in RAW_RUNNERS:
        chained = f"pip install some-package && {runner} some/path"
        remaining = _non_install_segments(chained)
        assert runner in remaining, (
            f"install-segment exclusion swallowed the chained {runner!r} "
            f"invocation instead of removing only the install segment"
        )


def test_every_referenced_script_exists_and_is_executable():
    for scripts in TEST_JOBS.values():
        for script in scripts:
            path = SUITES_DIR / script
            assert path.is_file(), f"{path} referenced by ci.yml but missing"
            assert path.stat().st_mode & 0o111, f"{path} is not executable"


def _step_index(job: dict, needle: str) -> int:
    for index, step in enumerate(job.get("steps", [])):
        if needle in step.get("run", ""):
            return index
    raise AssertionError(f"no step runs {needle!r}")


def test_starter_library_job_runs_the_check_fixture_suite():
    job = _jobs()["starter-library"]
    assert "scripts/suites/check-fixtures.sh" in "\n".join(_run_blocks(job))


def test_starter_library_job_lints_the_kit():
    job = _jobs()["starter-library"]
    lint = next(b for b in _run_blocks(job) if "lint_library_names.py" in b)
    assert "--kit" in lint


def test_kit_existence_check_precedes_the_lint():
    job = _jobs()["starter-library"]
    assert _step_index(job, "starter-kit/kit.json") < _step_index(job, "lint_library_names.py")


def test_ci_gate_waits_for_the_starter_library_job():
    assert "starter-library" in _jobs()["ci-gate"]["needs"]
