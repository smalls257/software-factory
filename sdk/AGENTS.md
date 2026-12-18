# SDK (standalone package) — AGENTS.md

See root `CLAUDE.md` for global principles. This file covers the standalone
`factory_sdk` Python package at `sdk/src/factory_sdk/`.

## Two surfaces, one package

The SDK has two distinct surfaces that never import each other:

| Surface | Path | When it runs |
|---------|------|--------------|
| **Builder & CLI** | `factory_sdk/dsl/` (`@loop`), `cli.py`, `loader.py`, `publish.py`, `client.py`, `doctor.py`, `dev.py` | Authoring and publish-time on a developer machine or CI. Produces JSON payloads and submits `loop@version` runs. |
| **Function Loader** | `factory_sdk/runner/loader.py` (`load_node_function`) | Runtime inside the worker, resolving dotted `function_ref` paths to node callables. |

## Architectural Rules

| ID | Rule |
|----|------|
| `SDK-R001` | Builder code does not import from `factory_sdk.runner.*`. |
| `SDK-R002` | `factory_sdk.runner.loader` does not import from `factory_sdk.dsl`/`cli`/`loader`/`publish`/`client` (the publish-time builder). |
| `SDK-R004` | `mypy --strict` on `factory_sdk/runner/**`. Builder is checked at default strictness. |

## Testing Rules

- Builder and CLI tests live under `sdk/tests/`.
- Loader unit tests live under `sdk/tests/runner/test_loader.py`.
