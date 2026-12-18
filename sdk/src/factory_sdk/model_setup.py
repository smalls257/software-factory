"""Bind one install-wide model to every registered agent version that declares none.

Starter-kit agents ship without a model on purpose (vendor and model identity live
in registry data, never in kit files), so a fresh install is refused at pin until
someone chooses from what its own model server serves.
"""
from __future__ import annotations

import httpx

from factory_sdk.wire import error_detail


class ModelSetupError(Exception):
    """A reason the operator can act on; the CLI prints it verbatim."""


KEYED_PROVIDER_NOTE = "keyed provider: using its listed models; the registry cannot call it"


def served_models(client: httpx.Client, provider_id: str | None) -> tuple[str, list[str]]:
    """(provider id, model ids its server serves); raises when it serves none or is unreachable."""
    provider_id, models, _ = served_models_noted(client, provider_id)
    return provider_id, models


def served_models_noted(client: httpx.Client, provider_id: str | None) -> tuple[str, list[str], str | None]:
    """`served_models` plus a note for the operator when the answer came from the stored list.

    The registry makes the live `/models` call, because the provider's base_url is
    written for the registry's network and may not resolve from this shell. It refuses
    a keyed provider (409: the worker holds the key, the registry cannot call it), so
    that one case reads the provider's stored `available_models` instead."""
    provider_id = provider_id or default_provider_id(client)
    reply = client.get(f"/providers/{provider_id}/models")
    if reply.status_code == 404:
        raise ModelSetupError(f"provider '{provider_id}' is not in the registry")
    if reply.status_code == 409:
        return provider_id, _listed_models(client, provider_id), KEYED_PROVIDER_NOTE
    if not reply.is_success:
        raise ModelSetupError(f"provider '{provider_id}' is unreachable ({reply.status_code}): {error_detail(reply)}")
    if not reply.json():
        raise ModelSetupError(f"provider '{provider_id}' serves no models; load one in your model server first")
    return provider_id, reply.json(), None


def _listed_models(client: httpx.Client, provider_id: str) -> list[str]:
    provider = _get_json(client, f"/providers/{provider_id}")
    listed = [entry["id"] if isinstance(entry, dict) else entry for entry in provider.get("available_models") or []]
    if not listed:
        raise ModelSetupError(f"provider '{provider_id}' needs a worker secret, so the registry cannot ask it for models, "
                              "and it lists none; add some with PUT /providers/<id> available_models")
    return listed


def activate_provider(client: httpx.Client, provider_id: str) -> bool:
    """Make the provider usable for pins; True when it was inactive. Binding a model is the operator's opt-in."""
    if _get_json(client, f"/providers/{provider_id}").get("is_active", True):
        return False
    reply = client.patch(f"/providers/{provider_id}", json={"is_active": True})
    if not reply.is_success:
        raise ModelSetupError(f"could not activate '{provider_id}' ({reply.status_code}): {error_detail(reply)}")
    return True


def default_provider_id(client: httpx.Client) -> str:
    providers = _get_json(client, "/providers")
    default = next((p for p in providers if p.get("is_default")), None)
    if default is None:
        raise ModelSetupError("the registry has no default provider; pass --provider <id>")
    return default["id"]


def bind_models(client: httpx.Client, model: str, provider_id: str,
                served: list[str] | None = None) -> list[str]:
    """Bind `model` to each agent version with no model; returns the `name@version`s bound."""
    if served is not None and model not in served:
        raise ModelSetupError(f"'{model}' is not served by '{provider_id}'; it serves: {', '.join(served)}")
    unbound = [row for row in _get_json(client, "/agent-definitions") if not _declares_model(row)]
    return [_bind_one(client, row, {"model": model, "provider_id": provider_id}) for row in unbound]


def _declares_model(row: dict) -> bool:
    return bool(str((row.get("model_binding") or {}).get("model") or "").strip())


def _bind_one(client: httpx.Client, row: dict, binding: dict) -> str:
    ref = f"{row['name']}@{row['version']}"
    reply = client.put(f"/agent-definitions/{row['name']}/versions/{row['version']}/model-binding",
                       json=binding, params={"namespace": row.get("namespace", "local")})
    if not reply.is_success:
        raise ModelSetupError(f"could not bind {ref} ({reply.status_code}): {error_detail(reply)}")
    return ref


def _get_json(client: httpx.Client, path: str):
    reply = client.get(path)
    if not reply.is_success:
        raise ModelSetupError(f"registry rejected GET {path} ({reply.status_code}): {error_detail(reply)}")
    return reply.json()
