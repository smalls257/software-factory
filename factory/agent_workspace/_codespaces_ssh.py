"""SSH command construction, private-host tunneling, and file/exec port for Codespaces."""

from __future__ import annotations

import ipaddress
import re
import shlex
import subprocess

from urllib.parse import urlsplit

from factory.agent_workspace import _sandbox_files as sandbox_files
from factory.agent_workspace._envelope import EXEC_TIMEOUT_SECONDS, PROVIDER_URL_KEYS
from factory.engines.selection import env_selects_cli

GH = "gh"
CONTAINER_WORKSPACE = "/workspace/repo"
CODESPACES_SHARED_ENV = "/workspaces/.codespaces/shared/.env"
# Per-run env handoff, sourced by every exec so secrets never ride in argv.
REMOTE_ENV_FILE = "/tmp/.factory_env"
TIMEOUT_EXIT_CODE = 124
LANGFUSE_KEYS = ("LANGFUSE_HOST", "LANGFUSE_BASE_URL")
# The CLI engine (the only engine a Codespace runs) reads its model endpoint from ANTHROPIC_BASE_URL.
MODEL_URL_KEYS = (*PROVIDER_URL_KEYS, "ANTHROPIC_BASE_URL")
TUNNEL_URL_KEYS = (*MODEL_URL_KEYS, *LANGFUSE_KEYS)
_PRIVATE_NAME_SUFFIXES = (".local", ".lan", ".internal", ".home.arpa")


def _gh(args: list[str], *, timeout: int, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [GH, *args], input=stdin, text=True, capture_output=True, timeout=timeout,
    )


def _is_private_host(host: str) -> bool:
    if host == "localhost" or host.endswith(_PRIVATE_NAME_SUFFIXES) or "." not in host:
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_private or address.is_loopback or address.is_link_local


def _private_endpoint(url: str) -> tuple[str, int] | None:
    """(host, port) when `url` names a host the Codespace cannot reach itself."""
    parts = urlsplit(url)
    if not parts.hostname or not _is_private_host(parts.hostname):
        return None
    if parts.port is None:
        raise ValueError(
            f"private model URL {url!r} needs an explicit port: the reverse tunnel "
            "binds that port inside the Codespace and cannot bind 80/443"
        )
    return parts.hostname, parts.port


def host_url_for_sandbox(url: str) -> str:
    """Point a private-host URL at the Codespace's own loopback, where -R lands."""
    endpoint = _private_endpoint(url)
    if endpoint is None:
        return url
    parts = urlsplit(url)
    return parts._replace(netloc=f"localhost:{endpoint[1]}").geturl()


def should_strip_ambient_key(env: dict[str, str]) -> bool:
    """Return True when ANTHROPIC_API_KEY would override ambient Enterprise SSO."""
    if "ANTHROPIC_API_KEY" not in env:
        return False
    if not env.get("ANTHROPIC_API_KEY", "").strip():
        return True
    if env.get("CLAUDE_CODE_USE_API_KEY") == "1":
        return False
    return (
        env.get("FACTORY_AUTH_MODE", "").strip().lower() == "ambient_sso"
        or env_selects_cli(env)
    )


def _reverse_forwards(env: dict[str, str]) -> list[str]:
    """`-R` flag for the private model endpoint, on its own host and port only.

    Langfuse is deliberately not tunneled: through it the Codespace could read every prompt and
    completion of every run, and a Codespace is the least-contained sandbox (F-21).
    """
    provider_url = next((env[k] for k in MODEL_URL_KEYS if env.get(k)), None)
    endpoint = _private_endpoint(provider_url) if provider_url else None
    if not endpoint:
        return []
    host, port = endpoint
    return ["-R", f"{port}:{host}:{port}"]


def _sandbox_env(env: dict[str, str]) -> dict[str, str]:
    strip_key = should_strip_ambient_key(env)
    return {
        k: (host_url_for_sandbox(v) if k in TUNNEL_URL_KEYS and v else v)
        for k, v in env.items()
        if not (strip_key and k == "ANTHROPIC_API_KEY")
    }


def _remote_command(cmd: list[str], env: dict[str, str], cwd: str) -> str:
    """Run `cmd` inside a `bash -lc` login shell preserving SSO, PATH, and secrets."""
    preamble = (
        f"set -a; "
        f"[ -f {CODESPACES_SHARED_ENV} ] && . {CODESPACES_SHARED_ENV}; "
        f"[ -f {REMOTE_ENV_FILE} ] && . {REMOTE_ENV_FILE}; "
        f"set +a; "
        'export PATH="$HOME/.local/bin:$HOME/.npm-global/bin:$PATH"; '
    )
    words = ["env", *(f"{k}={v}" for k, v in env.items())] if env else []
    inner = f"{preamble}cd {shlex.quote(cwd)} && exec {shlex.join([*words, *cmd])}"
    return shlex.join(["bash", "-lc", inner])


def _ssh_argv(sandbox_id: str, remote_command: str, ssh_flags: list[str]) -> list[str]:
    return [GH, "codespace", "ssh", "-c", sandbox_id, "--", "-T", *ssh_flags, remote_command]


def exec_in_sandbox(
    sandbox_id: str,
    cmd: list[str],
    cwd: str = CONTAINER_WORKSPACE,
    timeout: int | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run `cmd` in the Codespace; a command past `timeout` reports exit 124."""
    argv = _ssh_argv(sandbox_id, _remote_command(cmd, {}, cwd), [])
    try:
        return with_remote_exit_code(subprocess.run(
            argv, text=True, capture_output=True, timeout=timeout or EXEC_TIMEOUT_SECONDS,
        ))
    except subprocess.TimeoutExpired as exc:
        return subprocess.CompletedProcess(
            args=argv, returncode=TIMEOUT_EXIT_CODE, stdout=exc.stdout or "", stderr=str(exc),
        )


def interactive_argv(
    sandbox_id: str,
    cmd: list[str],
    env: dict[str, str],
    cwd: str = CONTAINER_WORKSPACE,
    isolation: object | None = None,
) -> list[str]:
    """argv for a long-lived ssh session with stdin held open and the model tunnel up."""
    remote = _remote_command(cmd, _sandbox_env(env), cwd)
    return _ssh_argv(sandbox_id, remote, _reverse_forwards(env))


def open_interactive_process(
    sandbox_id: str,
    cmd: list[str],
    env: dict[str, str],
    cwd: str = CONTAINER_WORKSPACE,
    isolation: object | None = None,
) -> subprocess.Popen:
    return subprocess.Popen(
        interactive_argv(sandbox_id, cmd, env, cwd, isolation),
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        start_new_session=True,
    )


def write_sandbox_file(sandbox_id: str, path: str, content: str) -> None:
    remote = shlex.join(["bash", "-c", sandbox_files.write_script(path)])
    result = subprocess.run(
        _ssh_argv(sandbox_id, remote, []), input=content, text=True, capture_output=True,
        timeout=sandbox_files.FILE_IO_TIMEOUT_SECONDS,
    )
    sandbox_files.require_written(result, path)


def read_sandbox_file(sandbox_id: str, path: str) -> str | None:
    remote = shlex.join(["bash", "-c", sandbox_files.read_script(path)])
    result = with_remote_exit_code(subprocess.run(
        _ssh_argv(sandbox_id, remote, []), text=True, capture_output=True,
        timeout=sandbox_files.FILE_IO_TIMEOUT_SECONDS,
    ))
    return sandbox_files.text_or_none(result, path)


# Real `gh codespace ssh` exits 1 for any failing remote command and names the real code only on
# stderr; callers that branch on a code (exit 3 = "file absent") would read every failure as 1.
_REMOTE_EXIT = re.compile(r"shell closed: exit status (\d+)")


def with_remote_exit_code(result: subprocess.CompletedProcess[str]) -> subprocess.CompletedProcess[str]:
    """The remote command's own exit code, recovered from gh's stderr when gh flattened it to 1."""
    codes = _REMOTE_EXIT.findall(result.stderr or "")
    if result.returncode == 1 and codes:
        result.returncode = int(codes[-1])
    return result
