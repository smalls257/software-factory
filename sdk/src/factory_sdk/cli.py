from __future__ import annotations

import json
import os
import time
from pathlib import Path

import click
import httpx

from factory_sdk.auth import auth_headers
from factory_sdk.cli_provider import provider_group
from factory_sdk.client import RunHandle, parse_loop_ref, submit_loop_run
from factory_sdk.dev import cmd_dev
from factory_sdk.init_env import InitOptions, InitReport, find_repo_root, initialize
from factory_sdk.doctor import ProbeResult, ProbeStatus, run_all_probes
from factory_sdk.loader import load_loop
from factory_sdk.model_setup import ModelSetupError, activate_provider, bind_models, served_models_noted
from factory_sdk.cli_env import PosixHostCommand, load_env_files
from factory_sdk.provider_setup import point_provider_at
from factory_sdk.publish import publish_loop
from factory_sdk.registry import registry_headers, registry_url
from factory_sdk.result import Err, Ok, Result
from factory_sdk.wire import open_client
from factory_sdk.worker_secrets_file import initialize_secrets_file_only

# Test seams — pytest replaces these with httpx.MockTransport instances.
_publish_transport: httpx.BaseTransport | None = None
_run_transport: httpx.BaseTransport | None = None

_TERMINAL_STATUSES = ("completed", "failed", "cancelled")
_POLL_SECONDS = 2
_MAX_POLL_FAILURES = 10


def _or_abort(result: Result):
    """Unwrap an Ok; turn an Err into the one-line CLI error the operator reads."""
    if isinstance(result, Err):
        raise click.ClickException(str(result.error))
    return result.value


@click.group()
def main():
    """Factory SDK — author, publish, and run Loops."""


@main.command()
@click.argument("file")
def preview(file: str):
    """Validate a `@loop` file and print the definition that `publish` would send."""
    click.echo(json.dumps(_load_loop_or_abort(file), indent=2))


@main.command()
@click.argument("file")
@click.option(
    "--context-service-url", "--base-url", "context_service_url",
    default="http://localhost:8090", help="Context service URL")
def publish(file: str, context_service_url: str):
    """Publish the `@loop` defined in FILE to context-service."""
    load_env_files()  # CONTEXT_SERVICE_API_KEY lives in .env; /loops requires it.
    payload = _load_loop_or_abort(file)
    click.echo(f"Publishing loop '{payload['name']}' to {context_service_url} ...")
    result = _or_abort(publish_loop(payload, context_service_url, transport=_publish_transport))
    click.echo(
        f"Published: {result.get('name', payload['name'])}@{result.get('version', '?')} "
        f"(loop_version_id={result.get('id', 'unknown')})")


def _load_loop_or_abort(file: str) -> dict:
    try:
        return _or_abort(load_loop(file))
    except (FileNotFoundError, ImportError, ValueError) as exc:
        raise click.ClickException(str(exc))


def _collect_params(_ctx: click.Context, _option: click.Parameter,
                    pairs: tuple[str, ...]) -> dict[str, str]:
    params: dict[str, str] = {}
    for pair in pairs:
        key, separator, value = pair.partition("=")
        if not separator or not key:
            raise click.BadParameter(f"{pair!r} must look like key=value")
        params[key] = value
    return params


@main.command()
@click.argument("loop_ref")
@click.option("--repo", required=True, help="GitHub repo (owner/name)")
@click.option("--task", "description", required=True, help="Task description")
@click.option("--project", default=None, help="Project name")
@click.option("--param", "params", multiple=True, callback=_collect_params,
              help="Loop parameter as key=value; repeatable")
@click.option("--api-url", default="http://localhost:5085", help="Orchestrator API URL")
@click.option("--no-follow", is_flag=True, help="Don't stream output, just submit")
def run(loop_ref: str, repo: str, description: str, project: str | None,
        params: dict[str, str], api_url: str, no_follow: bool):
    """Submit a published LOOP_REF (`name@version`) for immediate execution."""
    load_env_files()  # ORCHESTRATOR_API_KEY lives in .env; /api/tasks requires it.
    ref = _or_abort(parse_loop_ref(loop_ref))
    handle = _or_abort(submit_loop_run(
        ref, repo=repo, description=description, project=project, params=params,
        factory_url=api_url, transport=_run_transport))
    click.echo(f"Task created: {handle.task_id}")
    if not no_follow:
        _follow_if_started(handle, api_url)


def _follow_if_started(handle: RunHandle, api_url: str) -> None:
    if handle.run_id is None:
        click.echo("No run created yet. Check the dashboard.")
        return
    with open_client(base_url=api_url, headers=auth_headers(), transport=_run_transport) as client:
        final = _follow_run_output(client, handle.run_id)
    click.echo(f"\nRun {final}.")
    if final != "completed":
        raise click.exceptions.Exit(1)


def _follow_run_output(client: httpx.Client, run_id: str) -> str:
    """Stream run output until the run reaches a terminal status; return it."""
    offset = failures = 0
    while True:
        page = _fetch_output_page(client, run_id, offset)
        if isinstance(page, Err):
            failures = _record_poll_failure(failures, page.error)
        else:
            failures, offset = 0, offset + _echo_lines(page.value)
            if page.value.get("status", "running") in _TERMINAL_STATUSES:
                return page.value["status"]
        time.sleep(_POLL_SECONDS)


def _fetch_output_page(client: httpx.Client, run_id: str, offset: int) -> Result[dict, str]:
    try:
        resp = client.get(f"/api/runs/{run_id}/output", params={"offset": offset})
    except httpx.HTTPError as exc:
        return Err(str(exc))
    if resp.status_code != 200:
        return Err(f"output poll returned {resp.status_code}")
    return Ok(resp.json())


def _echo_lines(page: dict) -> int:
    lines = page.get("lines", [])
    for line in lines:
        click.echo(line.get("text", "") if isinstance(line, dict) else str(line), nl=False)
    return len(lines)


def _record_poll_failure(failures: int, reason: str) -> int:
    failures += 1
    if failures >= _MAX_POLL_FAILURES:
        raise click.ClickException(
            f"Lost connection to orchestrator after {failures} attempts: {reason}")
    return failures


_PROBE_MARKERS = {ProbeStatus.PASS: "✓", ProbeStatus.FAIL: "✗", ProbeStatus.DEFER: "…", ProbeStatus.WARN: "!"}


def _print_probe(r: ProbeResult) -> int:
    """Print one probe result; return 1 iff it should fail the doctor command.

    DEFER prints visibly (its own marker and status label) but is not a
    failure — it means the check could not run yet, not that it failed.
    """
    click.echo(f"  [{r.status.value}] {_PROBE_MARKERS[r.status]} {r.name}: {r.detail}")
    if r.remediation:
        click.echo(f"        → {r.remediation}")
    return 1 if r.status is ProbeStatus.FAIL else 0


@main.command(cls=PosixHostCommand)
def doctor():
    """Probe preconditions for `factory dev`. Exit 0 when all PASS."""
    load_env_files()
    results = run_all_probes(env=os.environ)
    failed = sum(_print_probe(r) for r in results)
    click.echo()
    if failed:
        click.echo(f"{failed} of {len(results)} probes failed.", err=True)
        raise click.exceptions.Exit(1)
    click.echo("All preconditions OK.")


@main.command(cls=PosixHostCommand)
@click.option("--owner", default=None, help="GitHub user or organization that owns your repositories")
@click.option("--model-host", default=None,
              help="Model server address (IP or host), or name:address, for LLAMA_HOST_ALIAS")
@click.option("--force", is_flag=True, help="Overwrite an existing .env (regenerates every secret)")
@click.option("--secrets-file-only", is_flag=True,
              help="Only create the worker secrets file (a worker host that already has its env files)")
def init(owner: str | None, model_host: str | None, force: bool, secrets_file_only: bool):
    """Write .env and factory/.env for this checkout: paths, secrets and GitHub token filled in."""
    if secrets_file_only:
        for note in _or_abort(initialize_secrets_file_only()):
            click.echo(note)
        return
    root = _or_abort(find_repo_root(Path.cwd()))
    report = _or_abort(initialize(root, InitOptions(owner, model_host, force)))
    _echo_init_report(report)


def _echo_init_report(report: InitReport) -> None:
    click.echo("Wrote .env")
    for label, keys in (("generated", report.generated), ("detected", report.detected),
                        ("taken from gh", report.from_gh)):
        if keys:
            click.echo(f"  {label}: {', '.join(keys)}")
    for note in report.notes:
        click.echo(f"  {note}")
    for item in report.needs_value:
        click.echo(f"  NEEDS A VALUE: {item}")
    click.echo("Next: factory dev, then factory setup-provider <model-server-url>")


@main.command("setup-provider")
@click.argument("base_url")
@click.option("--provider", default=None, help="Provider id; defaults to the registry's default provider")
def setup_provider(base_url: str, provider: str | None):
    """Point the provider at BASE_URL (the model server's root, without /v1) and list what it serves.

    BASE_URL must be reachable from inside the containers: use a LAN IP or
    host.docker.internal, never localhost. The served-model list comes from the
    registry's own request, so it proves the containers can reach the server.
    """
    load_env_files()
    try:
        with open_client(base_url=registry_url(os.environ), headers=registry_headers(os.environ)) as client:
            provider_id, served = point_provider_at(client, base_url, provider)
    except (ModelSetupError, httpx.HTTPError) as exc:
        raise click.ClickException(str(exc))
    click.echo(f"Provider '{provider_id}' now points at {base_url.rstrip('/')}")
    _echo_served(provider_id, served)


main.add_command(provider_group)


@main.command("setup-model")
@click.argument("model", required=False)
@click.option("--provider", default=None, help="Provider id; defaults to the registry's default provider")
def setup_model(model: str | None, provider: str | None):
    """List the models your provider serves, or bind MODEL to every agent that declares none."""
    load_env_files()
    try:
        with open_client(base_url=registry_url(os.environ), headers=registry_headers(os.environ)) as client:
            provider_id, served, note = served_models_noted(client, provider)
            if note:
                click.echo(note)
            if model is None:
                _echo_served(provider_id, served)
                return
            for ref in bind_models(client, model, provider_id, served=served):
                click.echo(f"  bound {ref} -> {model}")
            if activate_provider(client, provider_id):
                click.echo(f"  activated provider '{provider_id}'")
    except (ModelSetupError, httpx.HTTPError) as exc:
        raise click.ClickException(str(exc))


def _echo_served(provider_id: str, served: list[str]) -> None:
    click.echo(f"Provider '{provider_id}' serves:")
    for model_id in served:
        click.echo(f"  {model_id}")
    click.echo("Bind one to the starter-kit agents: factory setup-model <model>")


@main.command(cls=PosixHostCommand)
def dev():
    """Boot the dev stack: doctor → compose up -d → wait healthchecks → print URL."""
    # Only the root .env: it is what compose itself interpolates. The worker's factory/.env is
    # its container env_file, and exported here its settings leaked into compose's volume mounts.
    from dotenv import load_dotenv
    load_dotenv(".env", override=False)
    raise click.exceptions.Exit(cmd_dev())


if __name__ == "__main__":
    # `python -m factory_sdk.cli` sets __name__ to "__main__" but never calls main()
    # without this guard -- every command (including `publish`) silently no-ops with
    # exit 0, which is indistinguishable from success. Discovered running this task's
    # own acceptance test: `publish` produced no output and no error.
    main()
