"""`factory provider ...`: registry provider settings."""
from __future__ import annotations

import os

import click
import httpx

from factory_sdk.cli_env import load_env_files
from factory_sdk.model_setup import ModelSetupError
from factory_sdk.provider_setup import bind_secret_ref
from factory_sdk.registry import registry_headers, registry_url
from factory_sdk.wire import open_client


@click.group("provider")
def provider_group():
    """Registry provider settings."""


@provider_group.command("set-secret")
@click.argument("provider_id")
@click.argument("env_key")
@click.argument("secret_name")
def provider_set_secret(provider_id: str, env_key: str, secret_name: str):
    """Make PROVIDER_ID's ENV_KEY read the worker secret SECRET_NAME.

    Stores only the reference secret://SECRET_NAME. The value belongs in the
    worker's secrets file (FACTORY_SECRETS_FILE) as SECRET_NAME_UPPERCASED=...;
    this command never sees it.
    """
    load_env_files()
    try:
        with open_client(base_url=registry_url(os.environ), headers=registry_headers(os.environ)) as client:
            reference = bind_secret_ref(client, provider_id, env_key, secret_name)
    except (ModelSetupError, httpx.HTTPError) as exc:
        raise click.ClickException(str(exc))
    click.echo(f"Provider '{provider_id}' {env_key} now reads {reference}")
    click.echo(f"Add {secret_name.upper()}=<value> to the worker secrets file, then restart the worker.")
