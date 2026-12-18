"""Codespaces driver: every call is asserted at the `gh` argv boundary.

`GhStub` stands in for `subprocess.run` and answers the way the real CLI does:
`codespace create` prints the new codespace name on stdout, `codespace list
--json` prints a JSON array, and `codespace ssh` runs the remote command and
returns its exit status. Tests assert on the argv the driver built, because
that argv is the whole contract with the `gh` binary.
"""

from __future__ import annotations

import json
import shlex
import subprocess

import pytest

from factory.agent_workspace import _codespaces_ready as _ready, codespaces, dispatcher

RUN_ID = "0b6f1c1e-1111-4222-8333-444455556666"
CODESPACE = "octo-factory-abc123"
REPO_URL = "https://github.com/octo/widgets.git"


def _done(stdout: str = "", stderr: str = "", rc: int = 0, args=None):
    return subprocess.CompletedProcess(args=args or [], returncode=rc, stdout=stdout, stderr=stderr)


class GhStub:
    """Records every `gh` invocation; behavior is overridable per verb."""

    def __init__(self):
        self.calls: list[dict] = []
        self.ssh_results: list[subprocess.CompletedProcess] = []
        self.create_result = _done(stdout=f"{CODESPACE}\n")
        self.list_result = _done(stdout="[]")
        self.delete_result = _done()
        self.edit_result = _done()

    def __call__(self, argv, **kwargs):
        self.calls.append({"argv": argv, "input": kwargs.get("input"), "timeout": kwargs.get("timeout")})
        verb = argv[2] if argv[:2] == ["gh", "codespace"] else argv[0]
        return getattr(self, f"_{verb}")(argv)

    def _create(self, argv):
        return self.create_result

    def _list(self, argv):
        return self.list_result

    def _edit(self, argv):
        return self.edit_result

    def _delete(self, argv):
        return self.delete_result

    def _ssh(self, argv):
        return self.ssh_results.pop(0) if self.ssh_results else _done()

    def verbs(self) -> list[str]:
        return [c["argv"][2] for c in self.calls]

    def of(self, verb: str) -> list[dict]:
        return [c for c in self.calls if c["argv"][2] == verb]


@pytest.fixture
def gh(monkeypatch) -> GhStub:
    stub = GhStub()
    monkeypatch.setattr(subprocess, "run", stub)
    monkeypatch.setattr(_ready.time, "sleep", lambda _s: None)
    monkeypatch.delenv(codespaces.UNRESTRICTED_EGRESS_FLAG, raising=False)
    monkeypatch.delenv(codespaces.MACHINE_ENV, raising=False)
    return stub


def _create(**overrides):
    kwargs = {"repo_url": REPO_URL, "branch": "feat/x", "env_vars": {}, "run_id": RUN_ID}
    return codespaces.create_sandbox(**{**kwargs, **overrides})


# ── create_sandbox ───────────────────────────────────────────────────────────

def test_create_builds_the_documented_gh_create_argv(gh):
    name, workspace = _create()

    create = gh.of("create")[0]["argv"]
    assert create == [
        "gh", "codespace", "create", "-R", "octo/widgets",
        "-m", "basicLinux32gb", "--idle-timeout", "30m",
        "--display-name", f"factory-run-{RUN_ID}", "--retention-period", "24h",
    ]
    assert (name, workspace) == (CODESPACE, "/workspace/repo")


def test_machine_type_is_operator_configurable(gh, monkeypatch):
    monkeypatch.setenv(codespaces.MACHINE_ENV, "premiumLinux")
    _create()
    assert gh.of("create")[0]["argv"][gh.of("create")[0]["argv"].index("-m") + 1] == "premiumLinux"


def test_create_links_the_clone_to_the_shared_workspace_path(gh):
    _create()
    scripts = [c["argv"][-1] for c in gh.of("ssh")]
    assert any("ln -sfn /workspaces/widgets /workspace/repo" in s for s in scripts)


def test_env_vars_travel_on_stdin_never_in_argv(gh):
    _create(env_vars={"GITHUB_TOKEN": "ghs_secret value"})

    writes = [c for c in gh.of("ssh") if c["input"]]
    assert writes[0]["input"] == "export GITHUB_TOKEN='ghs_secret value'\n"
    assert all("ghs_secret" not in " ".join(c["argv"]) for c in gh.calls)


@pytest.mark.parametrize("url,slug", [
    ("https://github.com/octo/widgets.git", "octo/widgets"),
    ("https://x-access-token:tok@github.com/octo/widgets", "octo/widgets"),
    ("git@github.com:octo/widgets.git", "octo/widgets"),
])
def test_repo_slug_is_derived_from_every_clone_url_shape(url, slug):
    assert codespaces._repo_slug(url) == slug


def test_unparseable_repo_url_raises():
    with pytest.raises(ValueError, match="owner/repo"):
        codespaces._repo_slug("not a url")


def test_create_requires_a_run_id(gh):
    with pytest.raises(ValueError, match="run_id"):
        _create(run_id=None)
    assert gh.calls == []


def test_overlong_run_id_cannot_tag_a_codespace(gh):
    with pytest.raises(ValueError, match="too long"):
        _create(run_id="x" * 40)


def test_create_failure_raises_with_stderr_and_deletes_nothing(gh):
    gh.create_result = _done(stderr="HTTP 403: quota exceeded", rc=1)
    with pytest.raises(RuntimeError, match="quota exceeded"):
        _create()
    assert gh.verbs() == ["create"]


def test_a_codespace_that_never_answers_ssh_is_deleted_then_raises(gh):
    gh.ssh_results = [_done(rc=255, stderr="not ready")] * _ready.READY_ATTEMPTS
    with pytest.raises(RuntimeError, match="never accepted"):
        _create()
    assert gh.of("delete")[0]["argv"] == ["gh", "codespace", "delete", "-c", CODESPACE, "--force"]


def test_readiness_retries_until_ssh_answers(gh):
    gh.ssh_results = [_done(rc=255), _done(rc=255)]
    _create()
    assert len([c for c in gh.of("ssh")]) >= 4


# ── egress perimeter ─────────────────────────────────────────────────────────

def test_an_egress_allowlist_fails_loud_by_default(gh):
    with pytest.raises(ValueError, match="egress allowlist"):
        _create(egress_allowlist=["llm.internal.example.com"])
    assert gh.calls == []


def test_an_empty_allowlist_is_not_a_perimeter_request(gh):
    _create(egress_allowlist=[])
    assert gh.of("create")


def test_explicit_unrestricted_egress_opt_in_proceeds_and_warns(gh, monkeypatch, caplog):
    monkeypatch.setenv(codespaces.UNRESTRICTED_EGRESS_FLAG, "1")
    with caplog.at_level("WARNING"):
        _create(egress_allowlist=["llm.internal.example.com"])
    assert "UNRESTRICTED" in caplog.text
    assert gh.of("create")


@pytest.mark.parametrize("value", ["", "0", "true", "yes"])
def test_only_the_literal_one_opts_in(gh, monkeypatch, value):
    monkeypatch.setenv(codespaces.UNRESTRICTED_EGRESS_FLAG, value)
    with pytest.raises(ValueError, match="egress allowlist"):
        _create(egress_allowlist=["h.example.com"])


# ── exec_in_sandbox ──────────────────────────────────────────────────────────

def test_exec_runs_over_gh_ssh_with_cwd_and_quoted_words(gh):
    gh.ssh_results = [_done(stdout="ok\n")]

    result = codespaces.exec_in_sandbox(CODESPACE, ["git", "commit", "-m", "a b"], cwd="/workspace/repo")

    argv = gh.of("ssh")[0]["argv"]
    assert argv[:7] == ["gh", "codespace", "ssh", "-c", CODESPACE, "--", "-T"]
    remote_words = shlex.split(argv[-1])
    assert remote_words[:2] == ["bash", "-lc"]
    assert remote_words[2].endswith("cd /workspace/repo && exec git commit -m 'a b'")
    assert result.stdout == "ok\n"


def test_exec_sources_the_run_env_file_before_the_command(gh):
    codespaces.exec_in_sandbox(CODESPACE, ["true"])
    assert f". {codespaces.REMOTE_ENV_FILE}" in gh.of("ssh")[0]["argv"][-1]


def test_exec_timeout_reports_124(monkeypatch):
    def boom(argv, **kw):
        raise subprocess.TimeoutExpired(argv, 1, output="partial")

    monkeypatch.setattr(subprocess, "run", boom)
    result = codespaces.exec_in_sandbox(CODESPACE, ["sleep", "9"], timeout=1)
    assert (result.returncode, result.stdout) == (124, "partial")


def test_exec_nonzero_exit_is_returned_not_raised(gh):
    gh.ssh_results = [_done(rc=2, stderr="boom")]
    assert codespaces.exec_in_sandbox(CODESPACE, ["false"]).returncode == 2


# ── open_interactive_process / reverse forward ───────────────────────────────

def test_interactive_argv_holds_stdin_open_and_forwards_env():
    argv = codespaces.interactive_argv(
        CODESPACE, ["pi", "--mode", "rpc"], {"PI_MODEL": "m1"}, "/workspace/repo")
    assert argv[:7] == ["gh", "codespace", "ssh", "-c", CODESPACE, "--", "-T"]
    remote_words = shlex.split(argv[-1])
    assert remote_words[:2] == ["bash", "-lc"]
    assert remote_words[2].endswith("exec env PI_MODEL=m1 pi --mode rpc")
    assert "-R" not in argv


def test_private_model_host_gets_a_reverse_forward_and_a_loopback_url():
    env = {"OPENAI_BASE_URL": "http://192.168.1.50:8080/v1", "PI_MODEL": "m1"}

    argv = codespaces.interactive_argv(CODESPACE, ["pi"], env, "/workspace/repo")

    assert argv[argv.index("-R") + 1] == "8080:192.168.1.50:8080"
    assert "OPENAI_BASE_URL=http://localhost:8080/v1" in argv[-1]
    assert "192.168.1.50" not in argv[-1]


def test_pi_base_url_is_also_tunnelled():
    argv = codespaces.interactive_argv(
        CODESPACE, ["pi"], {"PI_BASE_URL": "http://llama.lan:9000/v1"}, "/workspace/repo")
    assert argv[argv.index("-R") + 1] == "9000:llama.lan:9000"


def test_a_private_engine_base_url_is_tunnelled_for_the_cli_engine():
    env = {"ANTHROPIC_BASE_URL": "http://host.docker.internal:8081", "PI_MODEL": "m1"}

    argv = codespaces.interactive_argv(CODESPACE, ["cli-stub"], env, "/workspace/repo")

    assert argv[argv.index("-R") + 1] == "8081:host.docker.internal:8081"
    assert "ANTHROPIC_BASE_URL=http://localhost:8081" in argv[-1]


def test_public_model_host_needs_no_tunnel_and_keeps_its_url():
    env = {"OPENAI_BASE_URL": "https://models.example.com/v1"}
    argv = codespaces.interactive_argv(CODESPACE, ["pi"], env, "/workspace/repo")
    assert "-R" not in argv
    assert "OPENAI_BASE_URL=https://models.example.com/v1" in argv[-1]


def test_private_model_url_without_a_port_raises_instead_of_dropping_the_tunnel():
    with pytest.raises(ValueError, match="explicit port"):
        codespaces.interactive_argv(
            CODESPACE, ["pi"], {"OPENAI_BASE_URL": "http://10.0.0.5/v1"}, "/workspace/repo")


def test_host_url_for_sandbox_matches_what_the_tunnel_exposes():
    assert codespaces.host_url_for_sandbox("http://127.0.0.1:8080/v1") == "http://localhost:8080/v1"
    assert codespaces.host_url_for_sandbox("https://api.example.com/v1") == "https://api.example.com/v1"


def test_open_interactive_process_pipes_stdio_over_the_built_argv(monkeypatch):
    captured = {}

    def fake_popen(argv, **kw):
        captured.update(argv=argv, **kw)
        return "proc"

    monkeypatch.setattr(subprocess, "Popen", fake_popen)

    proc = codespaces.open_interactive_process(CODESPACE, ["pi"], {}, "/workspace/repo")

    assert proc == "proc"
    assert captured["argv"][:5] == ["gh", "codespace", "ssh", "-c", CODESPACE]
    assert captured["stdin"] == captured["stdout"] == subprocess.PIPE


# ── files ────────────────────────────────────────────────────────────────────

def test_write_streams_content_over_ssh_stdin(gh):
    codespaces.write_sandbox_file(CODESPACE, "/sbx/home/.pi/agent/models.json", '{"k": 1}')

    call = gh.of("ssh")[0]
    assert call["input"] == '{"k": 1}'
    assert "mkdir -p /sbx/home/.pi/agent" in call["argv"][-1]
    assert "umask 077" in call["argv"][-1]


def test_write_failure_raises(gh):
    gh.ssh_results = [_done(rc=1, stderr="disk full")]
    with pytest.raises(RuntimeError, match="disk full"):
        codespaces.write_sandbox_file(CODESPACE, "/x/y", "c")


def test_read_returns_file_text(gh):
    gh.ssh_results = [_done(stdout='{"done": true}')]
    assert codespaces.read_sandbox_file(CODESPACE, "/workspace/repo/.pi-output/coder.json") == '{"done": true}'


def test_read_of_an_absent_file_is_none_not_empty_string(gh):
    gh.ssh_results = [_done(rc=3)]
    assert codespaces.read_sandbox_file(CODESPACE, "/nope") is None


def test_an_empty_file_is_empty_string_not_none(gh):
    gh.ssh_results = [_done(stdout="")]
    assert codespaces.read_sandbox_file(CODESPACE, "/empty") == ""


def test_read_failure_raises_rather_than_reporting_absent(gh):
    gh.ssh_results = [_done(rc=255, stderr="connection lost")]
    with pytest.raises(RuntimeError, match="connection lost"):
        codespaces.read_sandbox_file(CODESPACE, "/x")


# ── destroy / sweep ──────────────────────────────────────────────────────────

def test_destroy_deletes_by_codespace_name(gh):
    codespaces.destroy_sandbox(CODESPACE, "/workspace/repo")
    assert gh.calls[0]["argv"] == ["gh", "codespace", "delete", "-c", CODESPACE, "--force"]


def test_destroy_failure_is_logged_loudly_not_raised(gh, caplog):
    gh.delete_result = _done(rc=1, stderr="HTTP 500")
    with caplog.at_level("ERROR"):
        codespaces.destroy_sandbox(CODESPACE, "/workspace/repo")
    assert "HTTP 500" in caplog.text


def test_destroy_without_a_name_makes_no_gh_call(gh, caplog):
    with caplog.at_level("WARNING"):
        codespaces.destroy_sandbox(None, "/workspace/repo")
    assert gh.calls == [] and "nothing to delete" in caplog.text


class _Registry:
    def __init__(self, active: set[str], healthy: bool = True):
        self._active, self._healthy = active, healthy

    def is_healthy(self) -> bool:
        return self._healthy

    def active_ids(self) -> set[str]:
        return self._active


def _listing(*pairs: tuple[str, str]) -> str:
    return json.dumps([{"name": n, "displayName": d} for n, d in pairs])


def test_sweep_deletes_only_run_tagged_codespaces_whose_run_is_gone(gh, monkeypatch):
    gh.list_result = _done(stdout=_listing(
        ("cs-live", "factory-run-live"),
        ("cs-dead", "factory-run-dead"),
        ("cs-mine", "my personal dev box"),
    ))
    monkeypatch.setattr(codespaces, "_registry", lambda: _Registry({"live"}))

    codespaces.sweep_orphaned_sandboxes()

    assert gh.of("list")[0]["argv"] == ["gh", "codespace", "list", "--json", "name,displayName"]
    assert [c["argv"][4] for c in gh.of("delete")] == ["cs-dead"]


def test_sweep_skips_everything_when_the_registry_is_unreachable(gh, monkeypatch, caplog):
    monkeypatch.setattr(codespaces, "_registry", lambda: _Registry(set(), healthy=False))
    with caplog.at_level("WARNING"):
        codespaces.sweep_orphaned_sandboxes()
    assert gh.calls == [] and "registry unhealthy" in caplog.text


def test_sweep_list_failure_raises(gh, monkeypatch):
    gh.list_result = _done(rc=1, stderr="not logged in")
    monkeypatch.setattr(codespaces, "_registry", lambda: _Registry(set()))
    with pytest.raises(RuntimeError, match="not logged in"):
        codespaces.sweep_orphaned_sandboxes()


# ── dispatcher wiring ────────────────────────────────────────────────────────

def test_dispatcher_routes_codespaces_mode_to_the_driver(monkeypatch):
    captured = {}

    def fake_create(repo_url, branch, env_vars, **kwargs):
        captured.update(kwargs)
        return ("cs", "/workspace/repo")

    monkeypatch.setenv("FACTORY_SANDBOX_MODE", "codespaces")
    monkeypatch.setattr(codespaces, "create_sandbox", fake_create)

    result = dispatcher.create_sandbox(
        repo_url=REPO_URL, branch="main", env_vars={}, image="ignored:latest",
        run_id=RUN_ID, egress_allowlist=["h.example.com"],
    )

    assert result == ("cs", "/workspace/repo")
    assert captured == {"on_output": None, "run_id": RUN_ID, "egress_allowlist": ["h.example.com"]}


def test_dispatcher_does_not_demand_an_image_in_codespaces_mode(monkeypatch):
    monkeypatch.setenv("FACTORY_SANDBOX_MODE", "codespaces")
    monkeypatch.setattr(codespaces, "create_sandbox", lambda *a, **k: ("cs", "/w"))
    assert dispatcher.create_sandbox(REPO_URL, "main", {}, run_id=RUN_ID) == ("cs", "/w")


@pytest.mark.parametrize("name", [
    "destroy_sandbox", "exec_in_sandbox", "interactive_argv", "open_interactive_process",
    "write_sandbox_file", "read_sandbox_file", "sweep_orphaned_sandboxes", "host_url_for_sandbox",
])
def test_dispatcher_forwards_every_port_function_to_codespaces(monkeypatch, name):
    monkeypatch.setenv("FACTORY_SANDBOX_MODE", "codespaces")
    seen = []
    monkeypatch.setattr(codespaces, name, lambda *a, **k: seen.append((a, k)) or "sentinel")

    args = {
        "destroy_sandbox": ("cs", "/w"),
        "exec_in_sandbox": ("cs", ["ls"]),
        "interactive_argv": ("cs", ["pi"], {}),
        "open_interactive_process": ("cs", ["pi"], {}),
        "write_sandbox_file": ("cs", "/p", "c"),
        "read_sandbox_file": ("cs", "/p"),
        "sweep_orphaned_sandboxes": (),
        "host_url_for_sandbox": ("http://h:1",),
    }[name]

    getattr(dispatcher, name)(*args)

    assert len(seen) == 1


def test_an_unknown_sandbox_mode_raises_instead_of_running_on_the_host(monkeypatch):
    monkeypatch.setenv("FACTORY_SANDBOX_MODE", "codespace")  # typo
    with pytest.raises(ValueError, match="unknown FACTORY_SANDBOX_MODE"):
        dispatcher.exec_in_sandbox(None, ["ls"])
