"""The real-tinyproxy egress test skips without Docker, so CI must fail when it does (F-03)."""
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def test_ci_runs_the_suite_script_that_fails_on_a_skip():
    ci = (REPO / ".github/workflows/ci.yml").read_text()
    script = (REPO / "scripts/suites/egress-container.sh").read_text()
    assert "./scripts/suites/egress-container.sh" in ci
    assert "factory/tests/sandbox/test_egress_proxy_container.py" in script
    assert 'grep -q "SKIPPED"' in script and "exit 1" in script


def test_the_egress_container_test_still_exists_and_skips_only_without_docker():
    body = (REPO / "factory/tests/sandbox/test_egress_proxy_container.py").read_text()
    assert body.count("pytest.skip(") == 1 and 'pytest.skip("no Docker daemon")' in body
