"""The handoff file a role's extension writes, and how it is read back.

Prevents a God Class in role_runner and a Black Box on missing output: locating,
preparing, reading, validating and cleaning the file lives here, and a missing file
is always explained with its probable cause.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Type, TypeVar

from pydantic import BaseModel, ValidationError

from factory.agent_workspace import exec_in_sandbox, read_sandbox_file
from factory.agents.backends.pi import CONTAINER_WORKSPACE
from factory.role_missing_output import _MAX_PRESERVED_PAYLOAD_CHARS, _missing_output_error

T = TypeVar("T", bound=BaseModel)


def _output_file_path(role_cfg: dict, workspace: str, container_id: str | None = None) -> Path | None:
    """Where the role's handoff file lives: in the sandbox when there is one, else on the host."""
    output_file = role_cfg.get("output_file")
    if not output_file:
        return None
    return Path(CONTAINER_WORKSPACE if container_id else workspace) / output_file


def _recovered_verdict_after_kill(
    output_path: Path | None, schema: Type[T], container_id: str | None = None,
) -> T | None:
    """Recover a verdict that was written before pi's process was killed.

    Returns None (never raises) for every case that isn't a clean, schema-
    valid file — missing output_path, missing file, or a parse/validation
    failure all fall through to the caller's normal failure handling rather
    than being treated as evidence either way.
    """
    if output_path is None:
        return None
    parsed, _category, _error = _read_output(output_path, schema, [], [], "", container_id)
    return parsed


def _read_output(
    output_path: Path | None,
    schema: Type[T],
    tool_validation_errors: list[str],
    provider_errors: list[str] | None = None,
    assistant_text: str = "",
    container_id: str | None = None,
) -> tuple[T | None, str | None, str]:
    """Read from the extension output file if present; else parse is impossible.

    The file is read through the sandbox port when `container_id` is set, so a
    sandbox with no host bind-mount (a remote workspace) works the same way.

    Returns (parsed, category, error). category is set only on the
    missing-output branch, where `_missing_output_error` has evidence to name
    one of the three tracker #76 causes; every other branch (unreadable file,
    schema validation failure) has no such evidence and returns None.
    """
    if output_path is None:
        return None, None, "no output_file configured for this role"
    try:
        text = _read_output_text(output_path, container_id)
    except (OSError, RuntimeError) as exc:
        return None, None, f"could not read output file: {exc}"
    if text is None:
        category, message = _missing_output_error(
            output_path, tool_validation_errors, provider_errors or [], assistant_text,
            container_id,
        )
        return None, category, message
    return _validated_output(text, schema)


def _read_output_text(output_path: Path, container_id: str | None) -> str | None:
    """Handoff file content, or None when the agent never wrote it."""
    if container_id:
        return read_sandbox_file(container_id, str(output_path))
    return output_path.read_text() if output_path.exists() else None


def _validated_output(text: str, schema: Type[T]) -> tuple[T | None, str | None, str]:
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        return None, None, f"could not read output file: {exc}"
    try:
        return schema.model_validate(raw), None, ""
    except ValidationError as exc:
        return None, None, _validation_error_with_payload(exc, raw)


def _validation_error_with_payload(exc: ValidationError, raw: dict) -> str:
    """Attach the failing payload to the error so it survives past this call.

    Pydantic's own message only echoes the *offending field's* value — sibling
    fields are gone by the time anyone looks at a failed run. Without this,
    a "summary missing" error tells you nothing about what the model actually
    sent, which is exactly what made D3 undiagnosable from the production run.
    """
    payload = json.dumps(raw)[:_MAX_PRESERVED_PAYLOAD_CHARS]
    return f"{exc}\noffending payload: {payload}"


def _prepare_output_dir(output_path: Path | None, isolation, container_id: str | None = None) -> None:
    """Pre-create the output directory so the agent user can write into it.

    In a sandbox the directory is made there, by the sandbox's own user. On the
    host with unix_user isolation the workspace is owned by the agent user, so we
    create it via sudo as that user and open it to 0777 so the worker process can
    read and delete the output file after the agent writes it.
    """
    if output_path is None:
        return
    if container_id:
        _make_sandbox_dir(container_id, output_path.parent)
        return
    import subprocess
    from factory.isolation.unix_user import UnixUserIsolation
    if isinstance(isolation, UnixUserIsolation):
        subprocess.run(
            isolation.wrap_command(["mkdir", "-m", "0777", "-p", str(output_path.parent)]),
            check=True,
        )
    else:
        output_path.parent.mkdir(parents=True, exist_ok=True)


def _make_sandbox_dir(container_id: str, directory: Path) -> None:
    result = exec_in_sandbox(container_id, ["mkdir", "-p", str(directory)])
    if result.returncode != 0:
        raise RuntimeError(f"cannot create {directory} in sandbox: {result.stderr.strip()}")


def _cleanup_output(output_path: Path | None, container_id: str | None = None) -> None:
    if output_path is None:
        return
    if container_id:
        exec_in_sandbox(container_id, ["rm", "-f", str(output_path)])
    elif output_path.exists():
        output_path.unlink(missing_ok=True)
