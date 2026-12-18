"""Env-file loading and host preconditions shared by the CLI command modules."""
import click

from pathlib import Path

from factory_sdk.host_platform import native_windows_refusal, windows_drive_mount_refusal
from factory_sdk.init_env import find_repo_root
from factory_sdk.result import Ok
from factory_sdk.worker_secrets_file import secrets_file_path

# Every .env file a fresh clone needs to fill in before `factory dev` boots.
# override=False: a value already exported in the shell wins over the file —
# the file is a floor, not a forced override, so CI can inject real secrets
# over placeholder file values.
_ENV_FILES = (".env", "factory/.env", "context-service/.env")

class PosixHostCommand(click.Command):
    """A command that touches the host's paths, sockets or compose stack, so it refuses native Windows."""

    def invoke(self, ctx):
        reason = native_windows_refusal() or _drive_mount_refusal(_paths_that_need_a_linux_filesystem())
        if reason:
            raise click.ClickException(reason)
        return super().invoke(ctx)

def _paths_that_need_a_linux_filesystem() -> list[Path]:
    """The repo root can sit above the working directory, and the secrets file lives under home, so cwd alone proves neither."""
    paths = [Path.cwd(), secrets_file_path(Path.home()).parent]
    if isinstance(root := find_repo_root(Path.cwd()), Ok):
        paths.append(root.value)
    return paths

def _drive_mount_refusal(paths: list[Path]) -> str | None:
    return next((reason for path in paths if (reason := windows_drive_mount_refusal(path))), None)

def load_env_files() -> None:
    from dotenv import load_dotenv
    for path in _ENV_FILES:
        load_dotenv(path, override=False)
