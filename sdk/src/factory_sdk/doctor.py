"""factory doctor — pre-flight probes for the dev stack.

Pure functions of (env, run_cmd) so each probe is unit-testable without
real environment or real subprocesses. The CLI wires them to os.environ
and subprocess.run at the periphery.
"""
from __future__ import annotations

import subprocess
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from factory_sdk.doctor_github_app import (  # noqa: F401
    probe_github_app_permissions, probe_github_app_private_key,
)
from factory_sdk.doctor_host_paths import probe_factory_dir, probe_host_python  # noqa: F401
from factory_sdk.doctor_llm_provider import (  # noqa: F401
    _fetch_providers_http, _keyed_fetch, _url_reachable_http, probe_llm_provider,
)
from factory_sdk.probe_result import ProbeResult, ProbeStatus
from factory_sdk.doctor_worker_secrets import (  # noqa: F401
    orchestrator_fetch, probe_secret_literals, probe_worker_secrets,
)
from factory_sdk.registry import Fetch, keyed_fetch
from factory_sdk.setup_probes import probe_agent_models, probe_sandbox_images


_PLACEHOLDER_TOKEN = "ghp_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"


def probe_github_token(env: Mapping[str, str]) -> ProbeResult:
    val = env.get("GITHUB_TOKEN", "").strip()
    if not val:
        return ProbeResult(
            name="GITHUB_TOKEN",
            status=ProbeStatus.FAIL,
            detail="missing",
            remediation="set GITHUB_TOKEN=<your PAT> in .env (https://github.com/settings/tokens)",
        )
    if val == _PLACEHOLDER_TOKEN:
        return ProbeResult(
            name="GITHUB_TOKEN",
            status=ProbeStatus.FAIL,
            detail="placeholder value still in .env",
            remediation="replace the example token with a real PAT",
        )
    return ProbeResult(
        name="GITHUB_TOKEN",
        status=ProbeStatus.PASS,
        detail=f"set ({len(val)} chars)",
        remediation="",
    )


def probe_docker(
    run_cmd: Callable[..., Any] = subprocess.run,
) -> ProbeResult:
    """Pass when `docker info` exits 0. Fail with remediation otherwise."""
    try:
        proc = run_cmd(["docker", "info"], capture_output=True, text=True, timeout=5)
    except FileNotFoundError:
        return ProbeResult(
            name="docker",
            status=ProbeStatus.FAIL,
            detail="`docker` binary not on PATH",
            remediation="Install Docker Desktop or Docker Engine — see "
                        "https://docs.docker.com/engine/install/.",
        )
    except subprocess.TimeoutExpired as exc:
        # A daemon that is starting or wedged hangs `docker info`; doctor must report it, not crash.
        return ProbeResult(
            name="docker",
            status=ProbeStatus.FAIL,
            detail=f"`docker info` did not answer within {exc.timeout:g}s",
            remediation="Check that the Docker daemon is running and responsive, then retry.",
        )
    if proc.returncode != 0:
        return ProbeResult(
            name="docker",
            status=ProbeStatus.FAIL,
            detail=f"`docker info` exited {proc.returncode}: {proc.stderr.strip()[:120]}",
            remediation="Start Docker (Docker Desktop or `systemctl start docker`).",
        )
    return ProbeResult(
        name="docker",
        status=ProbeStatus.PASS,
        detail="Docker daemon reachable",
        remediation="",
    )


def _github_probes(
    env: Mapping[str, str],
    file_check: Callable[[str], bool],
    fetch_token_identity: Callable[[str], Any] | None = None,
) -> tuple[ProbeResult, ProbeResult, ProbeResult]:
    # Imported here because doctor_pat builds on this module's ProbeResult and probe_github_token.
    from factory_sdk.doctor_pat import github_auth_mode, probe_github_pat, probe_token_if_set

    if github_auth_mode(env) == "pat":
        unused = "not used (personal access token mode)"
        return (
            probe_github_pat(env, fetch_identity=fetch_token_identity),
            ProbeResult("github_app_private_key", ProbeStatus.PASS, unused, ""),
            ProbeResult("github_app_permissions", ProbeStatus.PASS, unused, ""),
        )
    gh_token = probe_token_if_set(env, fetch_token_identity) or probe_github_token(env)
    app_key = probe_github_app_private_key(env, exists=file_check)
    app_perms = probe_github_app_permissions(env)
    if app_key.status is ProbeStatus.PASS and app_perms.status is ProbeStatus.PASS and not env.get("GITHUB_TOKEN", "").strip():
        gh_token = ProbeResult("GITHUB_TOKEN", ProbeStatus.PASS, "not set (using GitHub App)", "")
    return gh_token, app_key, app_perms


def run_all_probes(
    env: Mapping[str, str],
    run_cmd: Callable[..., Any] = subprocess.run,
    dir_exists: Callable[[str], bool] | None = None,
    file_exists: Callable[[str], bool] | None = None,
    fetch_providers: Callable[[str], list[dict[str, Any]] | None] | None = None,
    check_url: Callable[[str], bool] | None = None,
    fetch_registry: Fetch | None = None,
    fetch_token_identity: Callable[[str], Any] | None = None,
    fetch_orchestrator: Fetch | None = None,
) -> list[ProbeResult]:
    """Run every probe in a fixed order, so output is deterministic and tests can index by name."""
    dir_check = dir_exists or (lambda p: Path(p).is_dir())
    file_check = file_exists or (lambda p: Path(p).is_file())
    gh_token, app_key, app_perms = _github_probes(env, file_check, fetch_token_identity)
    return [
        gh_token,
        probe_llm_provider(env, fetch_providers=fetch_providers, check_url=check_url,
                           fetch_registry=fetch_registry),
        probe_docker(run_cmd=run_cmd),
        probe_sandbox_images(env, run_cmd=run_cmd),
        probe_factory_dir(env, exists=dir_check),
        probe_host_python(env, exists=file_check),
        app_key,
        app_perms,
        probe_agent_models(env, fetch=fetch_registry),
        _codespaces_probe(env, fetch_token_identity),
        *_secret_custody_probes(env, fetch_registry, fetch_orchestrator),
    ]


def _secret_custody_probes(env: Mapping[str, str], fetch_registry: Fetch | None,
                           fetch_orchestrator: Fetch | None) -> list[ProbeResult]:
    registry = fetch_registry or keyed_fetch(env)
    return [probe_worker_secrets(registry, fetch_orchestrator or orchestrator_fetch(env)),
            probe_secret_literals(registry)]


def _codespaces_probe(env: Mapping[str, str], fetch_token_identity: Callable[[str], Any] | None) -> ProbeResult:
    # Imported here because doctor_codespaces builds on doctor_pat, which imports this module.
    from factory_sdk.doctor_codespaces import probe_codespaces_scope

    return probe_codespaces_scope(env, fetch_identity=fetch_token_identity)
