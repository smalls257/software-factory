"""Docker-based sandbox backend — one container per factory run.

Architecture:
  - A temp run directory is created with a docker-compose.yml and a repo/ subdir.
  - `docker compose up -d` starts the sandbox service; the container entrypoint
    clones the repo (via REPO_URL env var) into /workspace/repo, which is
    volume-mounted from the host's repo/ subdir.
  - A sentinel file (CLONE_SENTINEL, inside .git) written by the entrypoint signals
    the host that the clone is complete before any further operations proceed.
  - Agent and git operations run INSIDE the container via docker exec.
  - Build/test/lint commands also run inside the container.
  - `docker compose down` and temp dir removal clean up after the run.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable

from factory.agent_workspace._compose_yaml import yaml_scalar
from factory.agent_workspace._envelope import (
    EGRESS_BRIDGE_NETWORK,
    EXEC_TIMEOUT_SECONDS,
    PIDS_LIMIT,
    kernel_envelope_block,
    proxy_env,
    sidecar_name,
    write_egress_config,
)
from factory.stacks._shared.canonical_stacks import canonical_stacks, stack_images
from factory.agent_workspace import _sandbox_files as sandbox_files
from factory.engines.toolchain import ENGINES_LABEL, support_from_manifest_text
from factory.engines.types import EngineName, EngineSupport
from factory.result import Err, Result
from factory.agent_workspace.stack_owner import (
    STACK_LABEL,
    current_stack_role,
    owned_sandbox_filters,
)

logger = logging.getLogger(__name__)

CONTAINER_WORKSPACE = "/workspace/repo"
# Inside .git so git never tracks it: in the working tree, `git add -A` committed it into every PR.
# factory/docker/entrypoint.sh writes this exact path.
CLONE_SENTINEL = f"{CONTAINER_WORKSPACE}/.git/factory-cloned"
# The bind-mounted workspace folder belongs to the worker's root on a Linux host, so git inside the
# sandbox calls it "dubious ownership" and refuses every command, the agent's own included. Passed as
# environment config, safe.directory counts as command-line scope, which git honors for this setting.
_TRUST_THE_WORKSPACE_ENV = {
    "GIT_CONFIG_COUNT": "1",
    "GIT_CONFIG_KEY_0": "safe.directory",
    "GIT_CONFIG_VALUE_0": CONTAINER_WORKSPACE,
}
AGENT_VENV = "/opt/agent-venv"

CLONE_TIMEOUT_SECONDS = 120
# `docker compose up -d` returning success does not guarantee the very next
# `ps -q` sees the container; compose state can lag when several runs
# provision concurrently against one daemon. Bounded so a genuinely absent
# container still fails in seconds rather than at the clone deadline.
SANDBOX_FAILURE_LOG_LINES = 50
# Non-secret env keys worth keeping legible in a forensics dump. Everything
# else is redacted, so a secret added later is covered without a code change.
DIAGNOSTIC_ENV_KEYS = frozenset({
    "REPO_URL", "OPENAI_BASE_URL", "OPENAI_HOST", "PI_BASE_URL", "PI_MODEL",
    "PI_PROVIDER", "PI_CONTEXT_WINDOW", "LANGFUSE_BASE_URL", "HTTP_PROXY",
    "HTTPS_PROXY", "GITHUB_APP_ID", "GITHUB_APP_INSTALLATION_ID",
    "GITHUB_APP_PRIVATE_KEY_PATH", "FACTORY_CLONE_FILTER",
})
CONTAINER_ID_ATTEMPTS = 5
CONTAINER_ID_BACKOFF_SECONDS = 0.5
STOP_TIMEOUT_SECONDS = 600
DISK_LIMIT = "10G"

def _sandbox_image(stack: str | None) -> str:
    """Map a blueprint's canonical runtime stack to its sandbox image.

    Every failure to resolve a stack raises. There is deliberately no default
    image, because a default is indistinguishable from a correct answer at the
    only place anyone looks: a running container. An absent stack used to
    return the dotnet image with a WARNING, so a python run entered a dotnet
    toolchain and then failed downstream as apparent agent incompetence — the
    provisioning error was over before any symptom appeared. Raising costs one
    loud failure and buys back a readable symptom.
    """
    images = stack_images()
    if not stack:
        raise ValueError(_absent_stack_error(images))
    if stack in images:
        return images[stack]
    raise ValueError(_missing_image_error(stack, images))


def _absent_stack_error(images: dict[str, str]) -> str:
    """Worded deliberately apart from _missing_image_error: "nobody set a
    stack" is fixed upstream at the caller, "we don't know that stack" is
    fixed at the stack's own blueprint. One shared message sends the operator
    to the wrong file."""
    return (
        "No sandbox stack was supplied — the caller must name one of: "
        f"{', '.join(sorted(images))}. For a Temporal run this comes "
        "from the pin's 'stack' bound param; for a direct create_sandbox call "
        "it is the required `image` argument."
    )


def _missing_image_error(stack: str, images: dict[str, str]) -> str:
    """Distinguish "not a real stack" from "real stack, no image built" — the
    operator's fix differs: write a stack pipeline vs. build an image and
    declare it. Both fixes now live in factory/stacks/<name>/, which is why
    the message can name the file instead of sending them here."""
    if stack in canonical_stacks():
        return (
            f"No sandbox image configured for stack '{stack}' — a blueprint "
            f"declares it, but none declares a sandbox_image for it, so no "
            f"image was ever built. Build one and set sandbox_image in "
            f"factory/stacks/{stack}/blueprint.py."
        )
    return (
        f"Unknown sandbox stack '{stack}'. Known stacks: "
        f"{', '.join(sorted(images))}"
    )


def engine_support(image: str | None, binaries: dict[EngineName, str]) -> Result[EngineSupport]:
    """The engines `image` declares in its `factory.engines` label, read before any container exists.

    `binaries` is unused: an image declares engines by id, and a binary name is registry data.
    """
    if not image:
        return Err("docker sandbox mode requires an explicit image to read its engine manifest from")
    source = f"sandbox image {image}"
    label = _image_label(image, ENGINES_LABEL)
    if label is None:
        return Err(f"{source} is not available locally and could not be pulled; cannot read its engine manifest")
    if not label:
        return Err(f"{source} declares no engines ({ENGINES_LABEL} label missing); rebuild it from the current Dockerfile")
    return support_from_manifest_text(source, label)


def _image_label(image: str, label: str) -> str | None:
    """The label's value, "" when the image lacks it, None when the image cannot be inspected."""
    template = '{{ index .Config.Labels "%s" }}' % label
    inspected = _inspect_format(image, template)
    if inspected.returncode != 0:
        # Compose would pull on first use; the check must see the same image compose will run.
        subprocess.run(["docker", "pull", image], capture_output=True, text=True, timeout=600)
        inspected = _inspect_format(image, template)
    value = inspected.stdout.strip()
    return None if inspected.returncode != 0 else ("" if value == "<no value>" else value)


def _inspect_format(image: str, template: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", "image", "inspect", "--format", template, image],
        capture_output=True, text=True, timeout=30,
    )


def _compose_project(run_dir: str) -> str:
    return "factory-" + os.path.basename(run_dir).replace("_", "-").lower()


def _egress_extra_hosts_block() -> str:
    """Host aliases pinned into the EGRESS SIDECAR, not the sandbox.

    The sandbox sits on an `internal: true` network and never opens a socket
    to the LAN, so a hosts entry there can never be used — the sidecar is the
    only container that resolves an outbound name. The deployment already pins
    the provider host for every long-lived service (compose `extra_hosts`)
    because LAN DNS answers with a stale lease; the sidecar was introduced
    later and inherited none of it, so it resolved the provider to a dead
    address and tinyproxy returned 500 after a 75s connect hang. The agent saw
    only "Connection error." and zero tokens — the provider host was reachable
    the whole time, one hop away.
    """
    configured = [e.strip() for e in os.environ.get("EGRESS_EXTRA_HOSTS", "").split(",") if e.strip()]
    # host.docker.internal is how every compose service, and so `factory setup-provider`, names a
    # model server on the docker host; without it here a run resolved no model and produced zero
    # tokens while the registry, one network over, reached the same URL fine.
    names = {entry.split(":", 1)[0] for entry in configured}
    pinned = configured + ([] if _DOCKER_HOST in names else [f"{_DOCKER_HOST}:host-gateway"])
    entries = "\n".join(f"      - {yaml_scalar(entry)}" for entry in pinned)
    return f"    extra_hosts:\n{entries}\n"


_DOCKER_HOST = "host.docker.internal"


def _write_compose_file(
    run_dir: str,
    image: str,
    env_vars: dict[str, str],
    run_id: str | None = None,
    egress_allowlist: list[str] | None = None,
) -> str:
    """Render the run's compose file: hardened sandbox + its egress sidecar.

    The sandbox sits on a per-run INTERNAL network (no host route) and reaches
    the network only through the tinyproxy sidecar, which bridges out to the
    default-deny allowlist. The former shared-network join — which let the box
    reach context-service:8090/redis/temporal — is the Paper Tiger this kills.

    Because that proxy is the sandbox's ONLY route out, and the sandbox clones
    the repo through it as its first act, the sidecar must be listening before
    the sandbox starts. Compose runs services in parallel, so leaving that
    ordering undeclared made it a race the run lost roughly four times in five.
    """
    # run_id keys the egress sidecar name and the sandbox's HTTP_PROXY target; a
    # missing one would silently produce `egress-`/a degraded proxy. Fail loud.
    if not run_id:
        raise ValueError("_write_compose_file requires a run_id to name the egress sidecar")
    repo_dir = os.path.join(run_dir, "repo")
    egress_dir = write_egress_config(run_dir, egress_allowlist or [])
    sandbox_env = {**env_vars, **proxy_env(run_id), **_TRUST_THE_WORKSPACE_ENV}
    env_lines = "\n".join(f"      {k}: {yaml_scalar(v)}" for k, v in sandbox_env.items())
    egress_extra_hosts = _egress_extra_hosts_block()
    run_id_label = f"\n      factory.run_id: {yaml_scalar(run_id)}"
    sidecar = sidecar_name(run_id)

    content = f"""\
services:
  sandbox:
    image: {image}
    # PID 1 here is otherwise `tail -f /dev/null`, which never reaps: orphans of
    # exec'd commands would pile up as zombies against the pids limit.
    init: true
    labels:
      factory.sandbox: "true"
      {STACK_LABEL}: {yaml_scalar(current_stack_role())}{run_id_label}
    volumes:
      - {repo_dir}:{CONTAINER_WORKSPACE}
      # The rest of the image is read-only. Docker fills this volume from the image, so the
      # project's packages install into the environment `python` already points at.
      - {AGENT_VENV}
    environment:
{env_lines}
    stop_grace_period: {STOP_TIMEOUT_SECONDS}s
    deploy:
      resources:
        limits:
          cpus: "2"
          memory: 8G
          pids: {PIDS_LIMIT}
    storage_opt:
      size: "{DISK_LIMIT}"
{kernel_envelope_block()}
    networks:
      - sandbox_internal
    depends_on:
      egress-proxy:
        condition: service_healthy
  egress-proxy:
    image: factory-egress-proxy:dev
    container_name: {sidecar}
    healthcheck:
      test: ["CMD", "nc", "-z", "127.0.0.1", "8888"]
      interval: 1s
      timeout: 2s
      retries: 30
      start_period: 1s
    volumes:
      - {egress_dir}/tinyproxy.conf:/etc/tinyproxy/tinyproxy.conf:ro
      - {egress_dir}/allowlist:/etc/tinyproxy/allowlist:ro
{egress_extra_hosts}    networks:
      - sandbox_internal
      - egress_bridge

networks:
  sandbox_internal:
    internal: true
  egress_bridge:
    name: {EGRESS_BRIDGE_NETWORK}
"""
    path = os.path.join(run_dir, "docker-compose.yml")
    with open(path, "w") as f:
        f.write(content)
    return path


def _make_repo_dir(run_dir: str) -> str:
    """The bind-mounted folder the sandbox clones into, writable by whatever user the image runs as.

    The worker runs as root, so on a Linux host a plain makedirs leaves the folder root-owned and the
    sandbox's `agent` user cannot clone into it (Docker Desktop's file sharing hides this on a Mac).
    The images do not share a uid (1000, 1001 and 1655 today), so the folder is opened to all users
    instead of chowned to one; `run_dir` comes from mkdtemp (mode 0700), so no other host user can reach it.
    """
    repo_dir = os.path.join(run_dir, "repo")
    os.makedirs(repo_dir)
    os.chmod(repo_dir, 0o777)
    return repo_dir


def create_sandbox(
    repo_url: str,
    branch: str,
    env_vars: dict[str, str],
    image: str,
    on_output: Callable[[str], None] | None = None,
    run_id: str | None = None,
    egress_allowlist: list[str] | None = None,
) -> tuple[str, str]:
    """Start a sandbox container, clone the repo, and return (container_id, workspace).

    `image` is required. It used to default to None and be filled in by
    `_sandbox_image(None)` — a default argument standing in for a decision
    nobody upstream had made, which is the same fallback one layer up.
    """
    # Perimeter: the sandbox's only egress is the per-run sidecar keyed by run_id.
    # A missing run_id must fail here, loud, not degrade the isolation downstream.
    if not run_id:
        raise ValueError("create_sandbox requires a run_id (keys the egress sidecar + orphan sweep)")

    run_dir = tempfile.mkdtemp(prefix="factory-")
    repo_dir = _make_repo_dir(run_dir)

    project = _compose_project(run_dir)
    all_env = {**env_vars, "REPO_URL": repo_url}

    compose_file = _write_compose_file(
        run_dir, image, all_env, run_id=run_id, egress_allowlist=egress_allowlist,
    )

    _emit(on_output, f"[sandbox] Starting container for {repo_url} ...")
    logger.info("Starting sandbox: project=%s", project)
    t0 = time.monotonic()
    _compose_up(project, compose_file, run_dir)
    t_compose = time.monotonic() - t0
    logger.info("⏱ sandbox/compose-up: %.1fs", t_compose)

    container_id = _resolve_container_id_or_teardown(project, compose_file, run_dir)
    _emit(on_output, f"[sandbox] Container up ({t_compose:.1f}s). Cloning {repo_url} ...")

    logger.info("Waiting for repo clone ...")
    t_clone_start = time.monotonic()
    _wait_for_clone(container_id, project, compose_file, run_dir, on_output)
    t_clone = time.monotonic() - t_clone_start

    _emit(on_output, f"[sandbox] Clone complete ({t_clone:.1f}s). Starting pipeline ...")
    logger.info("⏱ sandbox/clone: %.1fs  total: %.1fs", t_clone, time.monotonic() - t0)
    logger.info("Sandbox ready: container=%s repo=%s", container_id[:12], repo_dir)
    return container_id, repo_dir


def _compose_up(project: str, compose_file: str, run_dir: str) -> None:
    try:
        result = subprocess.run(
            ["docker", "compose", "-p", project, "-f", compose_file, "up", "-d"],
            check=True, capture_output=True, text=True,
        )
    except subprocess.CalledProcessError as exc:
        shutil.rmtree(run_dir, ignore_errors=True)
        raise RuntimeError(f"Compose up failed: {exc.stderr}") from exc
    # compose narrates every network and container it creates, on stderr. Keeping
    # that only on the failure path made "up reported success but no container
    # exists" unanswerable without re-running the command by hand.
    logger.info(
        "compose up (project=%s) reported:\n%s", project, result.stderr.strip() or "(no output)"
    )


def _resolve_container_id_or_teardown(project: str, compose_file: str, run_dir: str) -> str:
    """Resolve the container id, tearing the half-built sandbox down if it cannot be."""
    try:
        return _resolve_container_id(project, compose_file)
    except RuntimeError:
        _log_sandbox_forensics(project, compose_file)
        _compose_down(project, compose_file)
        shutil.rmtree(run_dir, ignore_errors=True)
        raise


def _log_sandbox_forensics(project: str, compose_file: str) -> None:
    """Record what compose believes exists, before teardown erases the evidence.

    The teardown deletes run_dir, so by the time anyone reads the traceback the
    compose file that would explain an absent container is already gone.
    """
    listing = subprocess.run(
        ["docker", "compose", "-p", project, "-f", compose_file, "ps", "-a"],
        capture_output=True, text=True,
    )
    logger.error(
        "sandbox forensics (project=%s): ps -a rc=%s\n%s%s",
        project, listing.returncode, listing.stdout, listing.stderr,
    )
    logger.error(
        "sandbox forensics: compose file %s:\n%s",
        compose_file, _redact_secret_env(_read_text_or_reason(compose_file)),
    )


def _redact_secret_env(compose_yaml: str) -> str:
    """Strip env values from the dump. It goes to the shared worker log stream.

    The generated compose file carries a live GitHub App installation token and
    an OAuth token, so dumping it verbatim published working credentials to
    every reader of the logs -- and to the retention and tracing pipelines that
    consume them. Redaction is by allowlist, not by guessing which names look
    secret: a newly added secret must be redacted by default, never leaked
    because nobody thought to add it to a denylist.
    """
    return "\n".join(_redact_env_line(line) for line in compose_yaml.splitlines())


def _redact_env_line(line: str) -> str:
    match = re.match(r'^(\s*)([A-Z][A-Z0-9_]*):\s*"(.*)"\s*$', line)
    if not match or match.group(2) in DIAGNOSTIC_ENV_KEYS:
        return line
    indent, key, value = match.groups()
    return f'{indent}{key}: "(redacted, {len(value)} chars)"'


def _read_text_or_reason(path: str) -> str:
    try:
        with open(path) as f:
            return f.read()
    except OSError as exc:
        return f"(unreadable: {exc})"


def _resolve_container_id(project: str, compose_file: str) -> str:
    """The sandbox container id, or a loud failure — never an empty string.

    Returning "" for "compose reported nothing" made every downstream check
    silently unsatisfiable: the sentinel poll could not pass, so provisioning
    spun the full clone deadline and then blamed git for a container that was
    never resolved. The lookup is also retried, because compose state visibly
    lags a concurrent `up -d`.
    """
    for attempt in range(1, CONTAINER_ID_ATTEMPTS + 1):
        result = subprocess.run(
            ["docker", "compose", "-p", project, "-f", compose_file, "ps", "-q", "sandbox"],
            capture_output=True, text=True,
        )
        container_id = result.stdout.strip()
        if container_id:
            return container_id
        logger.warning(
            "No sandbox container from compose ps (attempt %d/%d, project=%s, rc=%s): %s",
            attempt, CONTAINER_ID_ATTEMPTS, project, result.returncode,
            (result.stderr or "").strip() or "(no stderr)",
        )
        if attempt < CONTAINER_ID_ATTEMPTS:
            time.sleep(CONTAINER_ID_BACKOFF_SECONDS)
    raise RuntimeError(_absent_sandbox_reason(project, compose_file))


def _absent_sandbox_reason(project: str, compose_file: str) -> str:
    """Why no *running* sandbox — a container that died must say so itself.

    `ps -q` lists running services only, so a container that exits during its
    entrypoint is invisible to the poll above and "never appeared" is simply
    false: it appeared, ran, and died. That false message cost a live
    acceptance run its diagnosis. The entrypoint is `set -euo pipefail` over a
    `git clone`, and git exits 128 for every fatal it has -- not-empty
    destination, disabled prompts, rejected credentials -- so the exit code
    alone cannot name the cause. Only the container's own output can.
    """
    exited = _exited_sandbox(project, compose_file)
    if exited is None:
        return (
            f"Sandbox container never appeared for project {project} after "
            f"{CONTAINER_ID_ATTEMPTS} compose ps attempts; compose up reported success"
        )
    container_id, exit_code, output = exited
    return (
        f"Sandbox container {container_id} (project {project}) exited ({exit_code}) "
        f"during startup instead of staying up. Its own output:\n{output}"
    )


def _exited_sandbox(project: str, compose_file: str) -> tuple[str, str, str] | None:
    """The dead sandbox container's id, exit code and output, if one exists."""
    listed = subprocess.run(
        ["docker", "compose", "-p", project, "-f", compose_file, "ps", "-aq", "sandbox"],
        capture_output=True, text=True,
    )
    ids = listed.stdout.split()
    if not ids:
        return None
    return ids[0], _container_exit_code(ids[0]), _container_output(ids[0])


def _container_exit_code(container_id: str) -> str:
    probe = subprocess.run(
        ["docker", "inspect", "-f", "{{.State.ExitCode}}", container_id],
        capture_output=True, text=True,
    )
    return probe.stdout.strip() or "unknown"


def _container_output(container_id: str) -> str:
    logs = subprocess.run(
        ["docker", "logs", "--tail", str(SANDBOX_FAILURE_LOG_LINES), container_id],
        capture_output=True, text=True,
    )
    return (logs.stdout + logs.stderr).strip() or "(no output)"


def _wait_for_clone(
    container_id: str,
    project: str,
    compose_file: str,
    run_dir: str,
    on_output: Callable[[str], None] | None,
) -> int:
    deadline = time.monotonic() + CLONE_TIMEOUT_SECONDS
    last_log_offset = 0
    while not _sentinel_exists_in_container(container_id):
        if _container_has_exited(container_id):
            _abort_clone(container_id, project, compose_file, run_dir, "git clone failed")
        if time.monotonic() > deadline:
            _emit(on_output, f"[sandbox] Clone timed out after {CLONE_TIMEOUT_SECONDS}s")
            _abort_clone(container_id, project, compose_file, run_dir,
                         f"Clone timed out after {CLONE_TIMEOUT_SECONDS}s")
        time.sleep(2)
        last_log_offset = _stream_container_logs(container_id, on_output, last_log_offset)
    return last_log_offset


def _container_has_exited(container_id: str) -> bool:
    """The entrypoint is `set -e` over `git clone`, so a dead container means git failed.

    Waiting for a sentinel a dead container can never write burned the whole
    clone timeout and then blamed a timeout for what was an auth failure.
    """
    probe = subprocess.run(
        ["docker", "inspect", "-f", "{{.State.Running}}", container_id],
        capture_output=True, text=True,
    )
    return probe.returncode == 0 and probe.stdout.strip() == "false"


def _abort_clone(container_id: str, project: str, compose_file: str, run_dir: str, headline: str) -> None:
    """Tear the sandbox down and raise with the container's own (redacted) output.

    Output is captured BEFORE teardown, which deletes the container and run
    dir; afterwards the only evidence would be the headline, which cannot say
    whether git failed to auth, reach the proxy, or never started.
    """
    clone_output = _container_output_tail(container_id)
    logger.error("%s. Container output:\n%s", headline, clone_output)
    _compose_down(project, compose_file)
    shutil.rmtree(run_dir, ignore_errors=True)
    raise RuntimeError(f"{headline}: {clone_output[-500:]}")


def _sentinel_exists_in_container(container_id: str) -> bool:
    """Check for clone sentinel via docker exec to avoid VirtioFS cache issues.

    On Docker Desktop for Mac, two independent bind mounts of the same host path
    can have stale views — checking inside the container bypasses this entirely.
    """
    result = subprocess.run(
        ["docker", "exec", container_id, "test", "-f", CLONE_SENTINEL],
        capture_output=True,
    )
    return result.returncode == 0


def _container_output_tail(container_id: str, lines: int = 40) -> str:
    """Last output from a container, for reporting a failure it caused."""
    result = subprocess.run(
        ["docker", "logs", "--tail", str(lines), container_id],
        capture_output=True, text=True,
    )
    text = (result.stdout + result.stderr).strip()
    return _redact_credentials(text) or "(container produced no output)"


# Clone failures echo the authenticated remote, so raw container output can
# carry a live token straight into the logs and into the raised exception.
_CREDENTIAL_IN_URL = re.compile(r"(https://)[^/@\s]+(@)")


def _redact_credentials(text: str) -> str:
    """Strip userinfo from any URL before the text reaches a log or an error."""
    return _CREDENTIAL_IN_URL.sub(r"\1***\2", text)


def _stream_container_logs(
    container_id: str,
    on_output: Callable[[str], None] | None,
    offset: int,
) -> int:
    if not on_output or not container_id:
        return offset
    result = subprocess.run(
        ["docker", "logs", container_id], capture_output=True, text=True,
    )
    all_lines = (result.stdout + result.stderr).splitlines()
    for line in all_lines[offset:]:
        on_output(f"[container] {line}\n")
    return len(all_lines)


def exec_in_sandbox(
    container_id: str,
    cmd: list[str],
    cwd: str = CONTAINER_WORKSPACE,
    timeout: int = EXEC_TIMEOUT_SECONDS,
) -> subprocess.CompletedProcess[str]:
    """Run a command inside the sandbox with a wall-clock bound.

    A command that exceeds the bound is reaped inside the container and reported
    as exit 124 (the GNU `timeout` convention, matching sandbox/runtime.py) — an
    unbounded exec is a Silent Fallback: the run looks alive while nothing stops it.

    The default 600s ceiling applies to build/test commands too — a long real build
    must pass an explicit larger `timeout=`, not rely on the default. The 124 reap is
    best-effort: `pkill -f cmd[0]` may miss a compiled/renamed child, so container
    teardown (destroy_sandbox) is the real backstop — do not over-trust the 124.
    """
    try:
        return subprocess.run(
            ["docker", "exec", "-w", cwd, container_id, *cmd],
            capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        _reap_runaway(container_id, cmd)
        return subprocess.CompletedProcess(
            args=exc.cmd, returncode=124, stdout=exc.stdout or "", stderr=str(exc),
        )


def _reap_runaway(container_id: str, cmd: list[str]) -> None:
    """Kill the timed-out process tree inside the container. pkill exit 1 == already gone."""
    proc = subprocess.run(
        ["docker", "exec", container_id, "pkill", "-9", "-f", cmd[0]],
        capture_output=True, text=True,
    )
    if proc.returncode not in (0, 1):
        logger.warning("reap runaway failed: container=%s stderr=%s", container_id[:12], proc.stderr)


# Containers reach host-side services (the model server, Langfuse) through the
# engine's host gateway name, never through the host's own loopback.
HOST_GATEWAY = "host.docker.internal"


def host_url_for_sandbox(url: str) -> str:
    """Rewrite a host-loopback URL to the address a container reaches the host at."""
    return url.replace("localhost", HOST_GATEWAY).replace("127.0.0.1", HOST_GATEWAY)


def interactive_argv(
    container_id: str,
    cmd: list[str],
    env: dict[str, str],
    cwd: str = CONTAINER_WORKSPACE,
    isolation: object | None = None,
) -> list[str]:
    """argv that runs `cmd` in the container with stdin held open.

    `isolation` is accepted for port parity and ignored: the container boundary
    is this backend's isolation, so a host-side strategy has nothing to wrap.
    """
    flags = [f for k, v in env.items() for f in ("-e", f"{k}={host_url_for_sandbox(v)}")]
    return ["docker", "exec", "-w", cwd, "-i", *flags, container_id, *cmd]


def open_interactive_process(
    container_id: str,
    cmd: list[str],
    env: dict[str, str],
    cwd: str = CONTAINER_WORKSPACE,
    isolation: object | None = None,
) -> subprocess.Popen:
    argv = interactive_argv(container_id, cmd, env, cwd, isolation)
    return subprocess.Popen(
        argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        start_new_session=True,
    )


def write_sandbox_file(container_id: str, path: str, content: str) -> None:
    result = subprocess.run(
        ["docker", "exec", "-i", container_id, "bash", "-c", sandbox_files.write_script(path)],
        input=content, text=True, capture_output=True,
        timeout=sandbox_files.FILE_IO_TIMEOUT_SECONDS,
    )
    sandbox_files.require_written(result, path)


def read_sandbox_file(container_id: str, path: str) -> str | None:
    result = subprocess.run(
        ["docker", "exec", container_id, "bash", "-c", sandbox_files.read_script(path)],
        text=True, capture_output=True, timeout=sandbox_files.FILE_IO_TIMEOUT_SECONDS,
    )
    return sandbox_files.text_or_none(result, path)


def destroy_sandbox(container_id: str, workspace: str) -> None:
    run_dir = os.path.dirname(workspace)
    project = _compose_project(run_dir)
    compose_file = os.path.join(run_dir, "docker-compose.yml")
    logger.info("Destroying sandbox: container=%s", container_id[:12] if container_id else "none")
    t0 = time.monotonic()
    _compose_down(project, compose_file)
    shutil.rmtree(run_dir, ignore_errors=True)
    logger.info("⏱ sandbox/destroy: %.1fs", time.monotonic() - t0)


def _registry():
    """Indirection for tests — returns a RunRegistry. Patched in unit tests."""
    from factory.run_registry import default_registry
    return default_registry()


def _run_id_for_container(container_id: str) -> str:
    # Empty string is load-bearing: it means "no run_id label" AND "docker inspect failed"
    # (racing container mid-sweep, vanished image). Callers MUST treat both as
    # "skip — unlabelled" rather than "orphan" so we never reap live or unknown runs.
    # No check=True by design: a vanished container must not abort the sweep loop.
    result = subprocess.run(
        ["docker", "inspect", "--format",
         "{{ index .Config.Labels \"factory.run_id\" }}", container_id],
        capture_output=True, text=True,
    )
    return (result.stdout or "").strip()


def sweep_orphaned_sandboxes() -> None:
    """Kill sandbox containers whose run_id is not in the active-run registry,
    along with each one's egress sidecar and per-run internal network.

    Fail-closed on Redis outage: if the registry cannot be reached we SKIP
    the sweep entirely rather than risk interpreting an unreachable registry
    as "no live runs" and killing everything. Unlabelled sandboxes (pre-
    registry / non-Temporal runner path) are also skipped.

    A sidecar left running after its sandbox is gone is a live egress path
    for a run that no longer exists, not just wasted compute — it is swept
    alongside the sandbox, not on a separate cycle.
    """
    ids = _fetch_sandbox_container_ids()
    if not ids:
        return
    registry = _registry()
    if not registry.is_healthy():
        logger.warning(
            "Orphan sweep skipped: registry unhealthy (found %d sandbox container(s))",
            len(ids),
        )
        return
    orphans = _partition_orphans(ids, registry.active_ids())
    if not orphans:
        return
    logger.info("Sweeping %d orphaned sandbox container(s): %s",
                len(orphans), [cid[:12] for cid, _ in orphans])
    # Networks must be read from `docker inspect` BEFORE the containers that
    # sit on them are removed — inspect on a gone container returns nothing.
    networks = [_internal_network_for_container(cid) for cid, _ in orphans]
    subprocess.run(["docker", "rm", "-f", "--", *(cid for cid, _ in orphans)], capture_output=True)
    _reclaim_egress_sidecars(orphans)
    _reclaim_internal_networks(networks)


def _fetch_sandbox_container_ids() -> list[str]:
    result = subprocess.run(
        ["docker", "ps", "-q", *owned_sandbox_filters()],
        capture_output=True, text=True,
    )
    return result.stdout.split()


def _partition_orphans(ids: list[str], active: set[str]) -> list[tuple[str, str]]:
    # Empty run_id (unlabelled or inspect-failed) is deliberately treated as
    # "skip", never "orphan" — see _run_id_for_container for the invariant.
    orphans: list[tuple[str, str]] = []
    for cid in ids:
        run_id = _run_id_for_container(cid)
        if not run_id:
            continue
        if run_id not in active:
            orphans.append((cid, run_id))
    return orphans


def _internal_network_for_container(container_id: str) -> str:
    """Return the per-run `*_sandbox_internal` network this container sits
    on, or "" if none is found — an unexpected shape must skip network
    reclaim, not guess a name to remove."""
    result = subprocess.run(
        ["docker", "inspect", "--format",
         "{{range $net, $_ := .NetworkSettings.Networks}}{{$net}} {{end}}", container_id],
        capture_output=True, text=True,
    )
    names = (result.stdout or "").split()
    return next((n for n in names if n.endswith("_sandbox_internal")), "")


def _reclaim_egress_sidecars(orphans: list[tuple[str, str]]) -> None:
    """Remove each orphan's egress sidecar by name — reuses `sidecar_name` so
    the reclaim path can never drift from how the sidecar was named at
    creation (factory/sandbox/egress_proxy.py)."""
    for _, run_id in orphans:
        subprocess.run(["docker", "rm", "-f", sidecar_name(run_id)], capture_output=True)


def _reclaim_internal_networks(networks: list[str]) -> None:
    """Best-effort: a network already gone (both attached containers reaped)
    or still in use (unexpected concurrent attach) must not abort reclaiming
    the rest of this sweep's orphans."""
    for network in networks:
        if network:
            subprocess.run(["docker", "network", "rm", network], capture_output=True)


# `-v` removes the sandbox's own volume; the repo is a bind mount and is not touched.
def _compose_down(project: str, compose_file: str) -> None:
    subprocess.run(
        ["docker", "compose", "-p", project, "-f", compose_file, "down",
         "-v", "--remove-orphans", "-t", "10"],
        capture_output=True,
    )


def _emit(on_output: Callable[[str], None] | None, line: str) -> None:
    if on_output:
        on_output(line + "\n")
