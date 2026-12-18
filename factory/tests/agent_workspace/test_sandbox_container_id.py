"""Container-id resolution: compose lag is retried, absence is raised.

Returning "" from the lookup used to be indistinguishable from a real id at
every call site below it, so an unresolved container spun the whole clone
deadline and surfaced as "Clone timed out" — the wrong subsystem entirely.
"""
import subprocess
from unittest.mock import patch

import pytest

from factory.agent_workspace import docker as d


def _compose_ps(stdout: str, returncode: int = 0, stderr: str = ""):
    return subprocess.CompletedProcess(["docker", "compose", "ps"], returncode, stdout, stderr)


def test_resolves_the_id_once_compose_state_catches_up():
    replies = [_compose_ps(""), _compose_ps(""), _compose_ps("39ecfb869545\n")]

    with patch.object(d.subprocess, "run", side_effect=replies), \
         patch.object(d.time, "sleep"):
        assert d._resolve_container_id("proj", "compose.yml") == "39ecfb869545"


def test_raises_when_no_container_ever_appears():
    # One extra empty reply: exhaustion now asks `ps -aq` whether a container
    # exists but is not running before it claims none was ever created.
    replies = [_compose_ps("")] * (d.CONTAINER_ID_ATTEMPTS + 1)

    with patch.object(d.subprocess, "run", side_effect=replies), \
         patch.object(d.time, "sleep"):
        with pytest.raises(RuntimeError, match="Sandbox container never appeared"):
            d._resolve_container_id("proj", "compose.yml")


def test_reports_the_compose_failure_rather_than_swallowing_it(caplog):
    replies = [_compose_ps("", returncode=1, stderr="no configuration file")] * (d.CONTAINER_ID_ATTEMPTS + 1)

    with patch.object(d.subprocess, "run", side_effect=replies), \
         patch.object(d.time, "sleep"), caplog.at_level("WARNING"):
        with pytest.raises(RuntimeError):
            d._resolve_container_id("proj", "compose.yml")

    assert "no configuration file" in caplog.text


def test_tears_the_half_built_sandbox_down_when_the_id_cannot_be_resolved(tmp_path):
    run_dir = tmp_path / "factory-run"
    run_dir.mkdir()
    downs = []

    with patch.object(d, "_resolve_container_id", side_effect=RuntimeError("never appeared")), \
         patch.object(d, "_log_sandbox_forensics"), \
         patch.object(d, "_compose_down", side_effect=lambda p, f: downs.append(p)):
        with pytest.raises(RuntimeError):
            d._resolve_container_id_or_teardown("proj", "compose.yml", str(run_dir))

    assert downs == ["proj"], "compose down must run so the container is not orphaned"
    assert not run_dir.exists(), "run dir must be removed so the temp tree is not leaked"


def test_captures_the_compose_file_before_teardown_destroys_it(tmp_path, caplog):
    """The teardown deletes run_dir. Anything read after it is gone, so the
    forensics must run first — asserting on the file's own contents pins the
    ordering rather than the mere fact that a log line was emitted."""
    run_dir = tmp_path / "factory-run"
    run_dir.mkdir()
    compose_file = run_dir / "docker-compose.yml"
    compose_file.write_text("services:\n  sandbox:\n    image: sentinel-image:probe\n")

    with patch.object(d, "_resolve_container_id", side_effect=RuntimeError("never appeared")), \
         patch.object(d, "_compose_down"), \
         patch.object(d.subprocess, "run", return_value=_compose_ps("NAME  STATUS\n")), \
         caplog.at_level("ERROR"):
        with pytest.raises(RuntimeError):
            d._resolve_container_id_or_teardown("proj", str(compose_file), str(run_dir))

    assert "sentinel-image:probe" in caplog.text, \
        "compose file must be captured while it still exists, not after rmtree"


def test_records_what_compose_thinks_exists_when_the_container_does_not(tmp_path, caplog):
    compose_file = tmp_path / "docker-compose.yml"
    compose_file.write_text("services: {}\n")

    with patch.object(d.subprocess, "run", return_value=_compose_ps("sandbox  Exited (1)\n")), \
         caplog.at_level("ERROR"):
        d._log_sandbox_forensics("proj", str(compose_file))

    assert "sandbox  Exited (1)" in caplog.text


def test_compose_up_reports_what_it_created_on_success(tmp_path, caplog):
    """compose narrates creation on stderr. Keeping that only on the failure
    path is what made "up succeeded, no container" unanswerable from logs."""
    created = subprocess.CompletedProcess(
        ["docker", "compose", "up"], 0, "", " Container factory-x-sandbox-1  Started\n"
    )

    with patch.object(d.subprocess, "run", return_value=created), caplog.at_level("INFO"):
        d._compose_up("proj", str(tmp_path / "compose.yml"), str(tmp_path))

    assert "factory-x-sandbox-1  Started" in caplog.text


# ── A container that started and died is not a container that never appeared ───
#
# `compose ps -q` lists RUNNING services. A sandbox whose entrypoint fails exits
# before the first poll, so every poll comes back empty and the old message --
# "never appeared ... compose up reported success" -- was flatly false while the
# forensics dump one line above showed `Exited (128)`. That false claim cost a
# live acceptance run its diagnosis: the operator looked for a provisioning bug
# that did not exist instead of at the entrypoint that actually failed.


def _sandbox_probe(*, running: str = "", all_ids: str = "", exit_code: str = "128", output: str = ""):
    """Answer each docker call by what it asks for, not by call order."""
    def run(cmd, **kwargs):
        if cmd[:2] == ["docker", "inspect"]:
            return subprocess.CompletedProcess(cmd, 0, exit_code + "\n", "")
        if cmd[:2] == ["docker", "logs"]:
            return subprocess.CompletedProcess(cmd, 0, output, "")
        stdout = all_ids if "-aq" in cmd else running
        return subprocess.CompletedProcess(cmd, 0, stdout, "")
    return run


def test_reports_the_exit_code_of_a_sandbox_that_died_during_startup():
    probe = _sandbox_probe(all_ids="c0ffee123456\n", exit_code="128", output="fatal: boom\n")

    with patch.object(d.subprocess, "run", side_effect=probe), \
         patch.object(d.time, "sleep"):
        with pytest.raises(RuntimeError) as exc_info:
            d._resolve_container_id("proj", "compose.yml")

    message = str(exc_info.value)
    assert "never appeared" not in message, "the container did appear — it exited"
    assert "c0ffee123456" in message
    assert "128" in message


def test_reports_the_dead_containers_own_output_not_just_its_exit_code():
    """git exits 128 for every fatal it has, so the code alone names nothing.

    An empty destination with bad credentials and a non-empty destination both
    exit 128 — proven by direct probe. Only the container's output separates
    them, so the raised error must carry it or the operator is still blind."""
    probe = _sandbox_probe(
        all_ids="c0ffee123456\n",
        output="fatal: destination path '/workspace/repo' already exists and is not an empty directory.\n",
    )

    with patch.object(d.subprocess, "run", side_effect=probe), \
         patch.object(d.time, "sleep"):
        with pytest.raises(RuntimeError) as exc_info:
            d._resolve_container_id("proj", "compose.yml")

    assert "already exists and is not an empty directory" in str(exc_info.value)


def test_keeps_the_never_appeared_claim_when_no_container_exists_at_all():
    """Guard against over-correcting: a genuinely absent container keeps its name."""
    probe = _sandbox_probe(all_ids="")

    with patch.object(d.subprocess, "run", side_effect=probe), \
         patch.object(d.time, "sleep"):
        with pytest.raises(RuntimeError, match="Sandbox container never appeared"):
            d._resolve_container_id("proj", "compose.yml")


# ── The forensics dump must not publish the credentials it dumps ───────────────
#
# The generated compose file carries a live GitHub App installation token and an
# OAuth token. Writing it verbatim to the shared worker log stream handed working
# credentials to every reader of those logs, and to the retention and tracing
# pipelines that consume them.


def test_forensics_redacts_secret_env_values(tmp_path, caplog):
    compose_file = tmp_path / "docker-compose.yml"
    compose_file.write_text(
        'services:\n'
        '  sandbox:\n'
        '    image: software-factory-sandbox-dotnet:latest\n'
        '    environment:\n'
        '      GITHUB_TOKEN: "ghs_liveinstallationtoken"\n'
        '      CLAUDE_CODE_OAUTH_TOKEN: "sk-ant-oat01-liveoauthtoken"\n'
        '      LANGFUSE_SECRET_KEY: "sk-lf-secret"\n'
    )

    with patch.object(d.subprocess, "run", return_value=_compose_ps("")), caplog.at_level("ERROR"):
        d._log_sandbox_forensics("proj", str(compose_file))

    dumped = caplog.text
    assert "ghs_liveinstallationtoken" not in dumped
    assert "sk-ant-oat01-liveoauthtoken" not in dumped
    assert "sk-lf-secret" not in dumped
    assert "GITHUB_TOKEN" in dumped, "the key must survive — which var was set is diagnostic"


def test_forensics_keeps_non_secret_env_legible(tmp_path, caplog):
    """Redaction is what makes the dump safe; it must not make it useless.

    Whether the clone target and provider endpoint are what the run intended is
    the first question asked of this dump, so those values stay readable."""
    compose_file = tmp_path / "docker-compose.yml"
    compose_file.write_text(
        '    environment:\n'
        '      REPO_URL: "https://github.com/example-org/health-api"\n'
        '      OPENAI_BASE_URL: "http://model-host.example:8081/v1"\n'
    )

    with patch.object(d.subprocess, "run", return_value=_compose_ps("")), caplog.at_level("ERROR"):
        d._log_sandbox_forensics("proj", str(compose_file))

    assert "https://github.com/example-org/health-api" in caplog.text
    assert "http://model-host.example:8081/v1" in caplog.text


def test_a_newly_added_secret_is_redacted_without_a_code_change():
    """Fail closed. A denylist of secret-looking names leaks the next one added."""
    redacted = d._redact_secret_env('      SOME_FUTURE_API_TOKEN: "supersecret"')
    assert "supersecret" not in redacted


# ── Shared sandbox env carries no ambient subscription credential ─────────────
# One container serves every agent of a run, so anything in its env is readable
# by all of them. The worker's OAuth token must never be rendered into it.

def test_create_sandbox_never_renders_the_worker_oauth_token(monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "sk-ant-oat01-worker-ambient-token")
    rendered: list[str] = []

    def capture_compose(project, compose_file, run_dir):
        with open(compose_file) as f:
            rendered.append(f.read())

    with patch.object(d, "_compose_up", side_effect=capture_compose), \
         patch.object(d, "_resolve_container_id_or_teardown", return_value="abc123def456"), \
         patch.object(d, "_wait_for_clone"):
        d.create_sandbox("https://example.invalid/r.git", "main", {}, "img:latest", run_id="run-1")

    assert "sk-ant-oat01-worker-ambient-token" not in rendered[0]
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in rendered[0]
