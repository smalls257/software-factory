# Catalog Nodes — AGENTS.md

See root `CLAUDE.md` for global principles. This file covers rules specific to catalog nodes.

## Purpose

Catalog nodes are **atomic, reusable units of infrastructure work**. Build a Docker image,
deploy via SSH, check a health URL, run agents, roll back a compose stack. Each
node receives `FactoryState` with execution context (params, secrets, env), does one thing,
and returns updated state. No orchestration, no graph awareness, no domain decisions about
what runs next.

A catalog node is the lowest layer of infrastructure action execution. It exists so that loops
compose infrastructure operations without knowing how any of them work internally.

## Principles at this Scale

- **Anchor** — The module-level `CATALOG_NODE` descriptor is the contract: name, description,
  input/output schemas, declared writes, timeout. Anyone can understand a node's capability
  without reading the implementation.
- **Shield** — Each node is a standalone module. Adding `run_agents` does not modify
  `deploy_over_ssh`. Removing `open_issue` breaks no other node. Nodes share only the
  `_base` interface.
- **Filter** — Technology noise (SSH handshakes, Docker CLI flags, PI subprocess framing)
  is absorbed inside the node. The caller sees only `FactoryState` in, `FactoryState` out.
- **Buffer** — Nodes are the I/O boundary. All external calls (SSH, HTTP, subprocess) live
  here. Pure loop-graph walking and edge evaluation never touch a socket.
- **Sensor** — Every node logs entry, success, and failure with correlation IDs from
  execution context (`run_id`, `project_id`, `env`). Failures surface via `state.error`,
  never swallowed.
- **Engine** — Nodes respect timeouts declared in `CATALOG_NODE.timeout_seconds`. No
  unbounded waits. No retry logic inside a node — retries are the loop graph's job
  via retry edges.

## Structure

Every catalog node module follows the same shape:

```python
# 1. CATALOG_NODE descriptor — the contract
CATALOG_NODE = CatalogNode(
    name="...",
    description="...",
    input_schema={...},
    output_schema={...},
    declared_writes=[...],
    timeout_seconds=...,
)

# 2. REQUIRED_SECRETS — optional, scope-qualified secret declarations
REQUIRED_SECRETS: list[SecretReq] = [...]

# 3. Implementation class extending CatalogNodeImpl
class MyNode(CatalogNodeImpl):
    async def run(self, state: FactoryState) -> FactoryState:
        ...

# 4. Module-level instance — loaded via function_ref
NODE_IMPL = MyNode()
```

## What Belongs Here

- Infrastructure operations: build, deploy, check health, roll back, open issues, run agents,
  start and wait for GitHub workflows, ask for help.
- Each as a standalone module with no cross-node imports.

## What Does Not Belong Here

- Orchestration logic — "run A then B" belongs in a Loop definition.
- Domain decisions — "if QA fails, go back to dev" belongs in Loop edges.
- Graph building or cycle-runner orchestration — that belongs in `composition/`, `pipeline/`, or `cycle_runner.py`.
- Any import from another catalog node module. Shared utilities live in `_base.py` (or `_github_client.py`).

## Error Contract

Nodes never raise to signal operational failure. Set `state.error` and return:

```python
state.error = "missing required param: host"
state.lifecycle_context = ctx
return state
```

Programmer errors (import failures, type errors) may raise — those indicate a broken node,
not a failed operation.

## Architectural Rules

| ID                   | Rule |
|----------------------|------|
| `CATALOG-NODE-R001`  | One module per node. No file contains two `NODE_IMPL` instances. |
| `CATALOG-NODE-R002`  | Every module exports `CATALOG_NODE` (descriptor) and `NODE_IMPL` (implementation). |
| `CATALOG-NODE-R003`  | No cross-node imports. Shared code lives in `_base.py` only. |
| `CATALOG-NODE-R004`  | `input_schema` and `output_schema` are JSON Schema objects. No Pydantic models in the descriptor. |
| `CATALOG-NODE-R005`  | `declared_writes` lists every context key the node may set. A node that writes a key not in `declared_writes` is a violation. |
| `CATALOG-NODE-R006`  | Operational failures surface via `state.error`. No bare `raise` for expected failure modes. |
| `CATALOG-NODE-R007`  | No `time.sleep` or unbounded waits. Respect `CATALOG_NODE.timeout_seconds`. |
| `CATALOG-NODE-R008`  | No retry logic inside a node. Retries are the loop graph's job. |
| `CATALOG-NODE-R009`  | Secrets accessed only via `ctx["secrets"]`. No `os.environ` reads for secret material. |
| `CATALOG-NODE-R010`  | No subprocess construction with `shell=True`. Use `list[str]` commands or named helpers. |
| `CATALOG-NODE-R011`  | Module stays <= 200 lines. Extract private helpers or split into `_impl` submodule if exceeded. |

## Actions

Every module is also an **action**. Rules (names and titles follow `docs/starter-library.md`):

- Export `ACTION` next to `CATALOG_NODE`, built with `describe_catalog_action(CATALOG_NODE, version=,
  title=, reads=, tags=, secrets=REQUIRED_SECRETS)`. The generator refuses a module whose `ACTION`
  omits its `REQUIRED_SECRETS`. Define `ACTION` below `REQUIRED_SECRETS`.
- After any change run `python scripts/gen_action_manifests.py`. It rewrites
  `context-service/src/seed_data/actions/<name>.json`. `--check` exits 1 when a manifest has drifted from its module.
- A change to an action's content needs a version bump in `ACTION` ("bump the version of <name>").
- A `check_*` action uses `factory.checks` and never reads the worker's disk; every probe goes
  through `exec_fn`. It writes `check_outcome`, and only a `check_*` action does. It ships `good`,
  `bad` and `empty` fixtures under `factory/tests/checks/fixtures/<check>/`.
- Names: lowercase words joined by `_`, at least two words. Run `python scripts/lint_library_names.py`.

Current actions in this folder: `ask_for_help`, `build_docker_image` (version 2),
`check_health_url`, `deploy_over_ssh`, `deploy_to_local_docker`, `open_issue`,
`rollback_local_docker`, `rollback_over_ssh`, `run_agents`, `start_github_workflow`,
`wait_for_github_workflow`.

## Testing Rules

- Every node gets a unit test in `factory/tests/catalog_nodes/test_{name}.py`.
- Happy path: correct `FactoryState` mutation, correct context writes.
- Error path: missing params, missing secrets, failed I/O → `state.error` set correctly.
- I/O is stubbed via fakes (not `MagicMock`). Integration tests for real I/O live in
  `factory/e2e/`.

## Example — Good

`check_health_url.py` is the target shape: concise, one external call (`httpx.get`),
clear input/output schemas, timeout-bounded, error surfaced via `state.error`.
