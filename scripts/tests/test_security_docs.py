"""The docs state the trust model before a newcomer starts the stack (security sweep F-27).

Violation prevented: Paper Tiger. A quickstart that works while silently exposing port 3000 and the
Docker socket meets the spec and fails the need; the warning must be where the reader already looks.
"""
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def _text(path: str) -> str:
    return (REPO / path).read_text(encoding="utf-8")


def test_security_policy_states_trust_model_and_reporting():
    policy = _text("SECURITY.md").lower()
    for topic in ("trust model", "port 3000", "docker socket", "untrusted", "reporting a vulnerability"):
        assert topic in policy, topic


def test_readme_and_getting_started_point_at_the_security_model():
    assert "SECURITY.md" in _text("README.md")
    started = _text("docs/getting-started.md")
    assert "## Security model" in started and "SECURITY.md" in started
