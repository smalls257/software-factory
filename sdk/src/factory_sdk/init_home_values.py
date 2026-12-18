"""The `factory init` values that depend on the model host and on the worker secrets file."""
from __future__ import annotations

from pathlib import Path

from factory_sdk.result import Err, Ok, Result
from factory_sdk.worker_secrets_file import ensure_secrets_file_noting

DEFAULT_ALIAS_NAME = "model-host"


def home_bound_values(model_host: str | None, home: Path, notes: list[str]) -> Result[dict[str, str], str]:
    """The values that depend on the model host and on the worker secrets file in the home directory."""
    alias = llama_alias(model_host)
    if isinstance(alias, Err):
        return alias  # before the file is created, so a typo does not leave a secrets file behind
    secrets_path = ensure_secrets_file_noting(home, notes)
    if isinstance(secrets_path, Err):
        return secrets_path
    values = {"FACTORY_SECRETS_FILE": str(secrets_path.value)}
    if alias.value:
        values |= {"LLAMA_HOST_ALIAS": alias.value, "LLAMA_CPP_URL": f"http://{alias.value.partition(':')[0]}:8081"}
    return Ok(values)


def llama_alias(model_host: str | None) -> Result[str | None, str]:
    """`name:target` for compose's extra_hosts; None keeps the template's default."""
    if model_host is None:
        return Ok(None)
    name, separator, target = model_host.partition(":")
    if not separator:
        return Ok(f"{DEFAULT_ALIAS_NAME}:{name}")
    if not name or not target:
        return Err(f"--model-host '{model_host}' must be an address or name:address")
    return Ok(model_host)
