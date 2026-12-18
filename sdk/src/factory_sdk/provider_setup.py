"""`factory setup-provider`: point a registry provider at the model server the
containers can really reach, then prove it through the registry.

The base_url must resolve from inside the containers (a LAN IP or
host.docker.internal), so the check is the registry's own `/models` call, never
a request from the developer's shell.
"""
from __future__ import annotations

import re

import httpx

from factory_sdk.model_setup import ModelSetupError, default_provider_id, served_models
from factory_sdk.wire import error_detail

_SECRET_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
_ENV_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def point_provider_at(client: httpx.Client, base_url: str,
                      provider_id: str | None) -> tuple[str, list[str]]:
    """Rewrite the provider's URLs, then return (provider id, models it serves)."""
    root = _normalized_root(base_url)
    provider_id = provider_id or default_provider_id(client)
    # PATCH merges env_vars key by key, so the client never reads (or re-sends) a credential.
    _patch_provider(client, provider_id, {
        "base_url": root,
        "env_vars": {"OPENAI_HOST": root, "OPENAI_BASE_URL": f"{root}/v1"},
    })
    return served_models(client, provider_id)


def bind_secret_ref(client: httpx.Client, provider_id: str, env_key: str, name: str) -> str:
    """Point one env var at `secret://<name>`; the value lives only in the worker's secrets file."""
    if not _ENV_KEY.match(env_key):
        raise ModelSetupError(f"'{env_key}' is not an environment variable name")
    if not _SECRET_NAME.match(name):
        raise ModelSetupError(
            # Not echoed: an operator who pastes the key value here must not see it printed back.
            "the secret name is not valid (a letter, then letters, digits or underscores; 64 max); "
            "give the NAME of the secret, never its value")
    reference = f"secret://{name.lower()}"
    _patch_provider(client, provider_id, {"env_vars": {env_key: reference}})
    return reference


def _normalized_root(base_url: str) -> str:
    root = base_url.strip().rstrip("/")
    if not root.startswith(("http://", "https://")):
        raise ModelSetupError(f"'{base_url}' must start with http:// or https://")
    return root


def _patch_provider(client: httpx.Client, provider_id: str, body: dict) -> None:
    reply = client.patch(f"/providers/{provider_id}", json=body)
    if reply.status_code == 404:
        raise ModelSetupError(f"provider '{provider_id}' is not in the registry")
    if not reply.is_success:
        raise ModelSetupError(
            f"could not update provider '{provider_id}' ({reply.status_code}): {error_detail(reply)}")
