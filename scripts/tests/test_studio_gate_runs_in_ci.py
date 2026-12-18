"""The Host/Origin gate tests must run against the image Studio ships, and CI must fail if they skip.

Without this, the CSRF/rebinding control can be broken while CI stays green: the gate tests skip
when the nginx image is absent, and an all-skipped file still exits 0 (a Paper Tiger).
"""
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
GATE_TEST = "scripts/tests/test_studio_nginx_gate.py"


def _dockerfile_nginx_image() -> str:
    text = (REPO / "frontend/Dockerfile").read_text()
    return re.search(r"^FROM (nginx:\S+@sha256:[0-9a-f]{64})", text, re.MULTILINE).group(1)


def test_gate_tests_run_the_digest_pinned_image_the_frontend_dockerfile_builds():
    gate = (REPO / GATE_TEST).read_text()
    assert "frontend/Dockerfile" in gate
    assert 'IMAGE = "nginx:alpine"' not in gate
    assert "@sha256:" in _dockerfile_nginx_image()


def test_ci_pulls_the_image_and_fails_when_a_gate_test_is_skipped():
    ci = (REPO / ".github/workflows/ci.yml").read_text()
    assert "docker pull" in ci and "frontend/Dockerfile" in ci
    assert "test_studio_nginx_gate" in ci
    assert re.search(r'gate_skipped=\$\(.*grep -c "SKIPPED"', ci)
    assert '"$gate_skipped" -ne 0' in ci
