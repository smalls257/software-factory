"""`factory init`: write `.env` and `factory/.env` so a fresh clone boots without hand editing.

Values are replaced in place, line by line, so the template's comments and order
survive. Nothing here prints a secret; the report names keys only.
"""
from __future__ import annotations

import os
import re
import secrets
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from factory_sdk.result import Err, Ok, Result
from factory_sdk.init_home_values import home_bound_values

GENERATED_SECRETS = (
    "ORCHESTRATOR_API_KEY", "CONTEXT_SERVICE_API_KEY", "GITHUB_WEBHOOK_SECRET",
    "JIRA_WEBHOOK_SECRET", "FACTORY_WEBHOOK_SECRET", "HOST_CLI_BRIDGE_TOKEN",
    # Infrastructure passwords: no service may start on a default that is public in the repo.
    "POSTGRES_PASSWORD", "REDIS_PASSWORD", "LANGFUSE_DB_PASSWORD", "LANGFUSE_REDIS_PASSWORD",
    "LANGFUSE_CLICKHOUSE_PASSWORD", "LANGFUSE_MINIO_PASSWORD",
)
_PLACEHOLDER_OWNER = "your-org-or-user"


@dataclass
class InitReport:
    """Which keys came from where; values are never stored here."""
    generated: list[str] = field(default_factory=list)
    detected: list[str] = field(default_factory=list)
    from_gh: list[str] = field(default_factory=list)
    needs_value: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class InitOptions:
    owner: str | None
    model_host: str | None
    force: bool


def find_repo_root(start: Path) -> Result[Path, str]:
    for candidate in (start, *start.parents):
        if (candidate / "docker-compose.yml").is_file() and (candidate / ".env.example").is_file():
            return Ok(candidate)
    return Err(f"no software-factory checkout found at or above {start}; run this from the repo")


def initialize(root: Path, options: InitOptions, home: Path | None = None) -> Result[InitReport, str]:
    """Write both env files; refuses to touch an existing `.env` unless forced."""
    env_path = root / ".env"
    if env_path.exists() and not options.force:
        return Err(f"{env_path} already exists; re-run with --force to overwrite it "
                   "(this regenerates every secret)")
    home = home or Path.home()
    report = InitReport()
    token = _github_token(report)
    home_bound = home_bound_values(options.model_host, home, report.notes)
    if isinstance(home_bound, Err):
        return home_bound
    values = _root_values(root, home, options, token, home_bound.value, report)
    _write_private(env_path, _fill((root / ".env.example").read_text(), values))
    _write_worker_env(root, values, token, options.force, report)
    return Ok(report)


def _root_values(root: Path, home: Path, options: InitOptions, token: str,
                 home_bound: dict[str, str], report: InitReport) -> dict[str, str]:
    values = _host_path_values(root, home, token, report)
    for key in GENERATED_SECRETS:
        values[key] = secrets.token_urlsafe(32)
    report.generated += GENERATED_SECRETS
    values |= home_bound
    _apply_owner(values, options, report)
    return values


def _host_path_values(root: Path, home: Path, token: str, report: InitReport) -> dict[str, str]:
    tmp_dir = home / ".software-factory" / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    report.detected += ["HOST_FACTORY_DIR", "HOST_HOME", "HOST_FACTORY_TMP", "HOST_PYTHON_EXECUTABLE"]
    return {
        "HOST_FACTORY_DIR": str(root / "factory"),
        "HOST_HOME": str(home),
        "HOST_FACTORY_TMP": str(tmp_dir),
        "HOST_PYTHON_EXECUTABLE": str(_venv_python(root)),
        "GITHUB_AUTH_MODE": "pat",
        "GITHUB_TOKEN": token,
    }


def _apply_owner(values: dict[str, str], options: InitOptions, report: InitReport) -> None:
    if options.owner:
        values["GITHUB_OWNER"] = options.owner
    else:
        report.needs_value.append(f"GITHUB_OWNER (still the placeholder '{_PLACEHOLDER_OWNER}')")


def _venv_python(root: Path) -> Path:
    venv_python = root / ".venv" / "bin" / "python"
    running = Path(sys.executable).absolute()
    # A venv's python is a symlink; resolving it would point outside the venv.
    return running if running.is_relative_to(root / ".venv") else venv_python


def _github_token(report: InitReport) -> str:
    """GITHUB_TOKEN from the environment, else `gh auth token`; blank when neither exists."""
    if (existing := os.environ.get("GITHUB_TOKEN", "").strip()):
        report.detected.append("GITHUB_TOKEN")
        return existing
    if (from_gh := _gh_auth_token()):
        report.from_gh.append("GITHUB_TOKEN")
        return from_gh
    report.needs_value.append(
        "GITHUB_TOKEN (install and log in with `gh auth login`, then re-run `factory init --force`, "
        "or paste a token with repo and workflow scopes into .env and factory/.env)")
    return ""


def _gh_auth_token() -> str:
    gh = shutil.which("gh")
    if gh is None:
        return ""
    done = subprocess.run([gh, "auth", "token"], capture_output=True, text=True, timeout=15)
    return done.stdout.strip() if done.returncode == 0 else ""


_APP_SETTINGS = (
    "GITHUB_APP_ID", "GITHUB_APP_INSTALLATION_ID", "GITHUB_APP_PRIVATE_KEY_PATH",
    "REVIEWER_GITHUB_APP_ID", "REVIEWER_GITHUB_APP_INSTALLATION_ID", "REVIEWER_GITHUB_APP_PRIVATE_KEY_PATH",
)


def _write_worker_env(root: Path, values: dict[str, str], token: str, force: bool,
                      report: InitReport) -> None:
    """The worker's env_file; compose refuses to start without it."""
    path = root / "factory" / ".env"
    if path.exists() and not force:
        report.notes.append("kept existing factory/.env; its ORCHESTRATOR_API_KEY must equal the one in .env")
        return
    shared = {key: values[key] for key in ("ORCHESTRATOR_API_KEY", "GITHUB_AUTH_MODE")}
    shared["GITHUB_TOKEN"] = token
    # The template's App ids and key paths are placeholders; left in, they read as App settings
    # that exist, and a key path like ~/.ssh/... reached compose as an invalid volume mount.
    shared |= {key: "" for key in _APP_SETTINGS}
    _write_private(path, _fill((root / "factory" / ".env.example").read_text(), shared))
    report.notes.append("wrote factory/.env (worker: same ORCHESTRATOR_API_KEY, GITHUB_TOKEN, GITHUB_AUTH_MODE)")


def _fill(template: str, values: dict[str, str]) -> str:
    """Replace `KEY=...` lines in place; keys absent from the template are appended."""
    remaining = dict(values)
    lines = [_filled_line(line, remaining) for line in template.splitlines()]
    lines += [f"{key}={value}" for key, value in remaining.items()]
    return "\n".join(lines) + "\n"


def _filled_line(line: str, remaining: dict[str, str]) -> str:
    match = re.match(r"([A-Za-z_][A-Za-z0-9_]*)=", line)
    if match and match.group(1) in remaining:
        return f"{match.group(1)}={remaining.pop(match.group(1))}"
    return line


def _write_private(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as handle:
        handle.write(text)
    path.chmod(0o600)  # os.open's mode is ignored when --force overwrites an existing file
