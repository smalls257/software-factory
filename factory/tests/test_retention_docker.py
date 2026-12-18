"""Docker pruner invokes image prune (with age filter) and volume prune."""
import subprocess

from factory.retention.docker_clean import prune_docker


def test_prune_docker_invokes_image_and_volume_prune(monkeypatch):
    calls: list[list[str]] = []

    def fake_run(argv, **kwargs):
        calls.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr("factory.retention.docker_clean.subprocess.run", fake_run)

    prune_docker(days=7)

    assert any(c[:3] == ["docker", "image", "prune"] for c in calls)
    assert any(c[:3] == ["docker", "volume", "prune"] for c in calls)
    assert any("until=168h" in " ".join(c) for c in calls)
