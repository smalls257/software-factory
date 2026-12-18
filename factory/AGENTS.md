# Factory (Top-Level) — AGENTS.md

See root `CLAUDE.md` for global principles. This file covers rules specific to the top-level
factory Python module.

## Purpose

The factory top-level is the **Python-side Buffer** between the outbound HTTPS cycle-lease
supervisor (`worker_loop` / `cycle_runner`) and the pipeline nodes. It translates claimed cycle
inputs into `FactoryState`, routes to the correct node functions or generic agent engine, manages
sandboxes, publishes Redis events, and bridges external systems (GitHub, PI subprocess, LLM
backends). No domain decisions live here; those belong in `nodes/` and `pipeline/`.

Every file at this level is an adapter or a contract type. It speaks the cycle-lease protocol on
one side and the pipeline's `FactoryState` contract on the other.

## Principles at this Scale

- **Anchor** — Adapter names declare the capability they provide (`publish_node_started`,
  `get_installation_token`, `create_sandbox`). The business intent is visible at the call site.
- **Shield** — Each file owns one responsibility; swapping a sandbox strategy or event transport
  touches exactly one file and leaves all others unchanged.
- **Filter** — Technology noise (lease renewal loops, Docker exec flags, JWT minting, JSONL
  framing) is absorbed here. Upstream pipeline nodes see only `FactoryState`.
- **Buffer** — Core composition logic passes the Airplane Test; it has no import of Docker,
  Redis, or subprocess. This layer holds the runtime adapters.
- **Sensor** — Every layer-boundary crossing (cycle claim, sandbox creation, event publish,
  subprocess spawn) is logged with correlation IDs. Failures are never silent.
- **Engine** — Subprocess fan-out and lease heartbeat scheduling are the performance-sensitive
  paths. Keep them lean.

## What Belongs Here

- **Sandbox port** (`agent_workspace/`: `dispatcher.py` over `local.py`, `docker.py`, `codespaces.py`) —
  one unified workspace interface (create, destroy, exec, interactive process/argv, file read/write,
  host-URL translation, sweep). Callers (`pi.py`, `role_runner.py`) use it exclusively: no Docker
  CLI literals and no host bind-mount assumptions outside the backend modules.
- **Cycle execution & worker loop** (`worker_loop.py`, `cycle_runner.py`, `cycle_checkpoint.py`,
  `cycle_nested.py`, `node_executor.py`, `generic_agent_runner.py`, `pipeline_setup.py`,
  `workspace_prep.py`) — outbound HTTPS cycle-lease polling, closure walking, and sandbox setup.
- **Redis event publisher** (`publisher.py`) — translates live node and gate facts into stream payloads.
- **Agent backend abstraction** (`agent_backend.py`, with its per-engine call adapters in `engine_runners.py`) — backend selection and the two dispatch tables keyed by engine id (`pi`, `cli`).
- **Role-validated wrapper** (`role_runner.py`) — enforces role contract and output schema validation.
- **GitHub App token minter** (`github_app.py`) — JWT construction and token exchange only.
- **Supporting types and utilities** (`state.py`, `prompts.py`, `merge_policy.py`,
  `observability.py`, `output_buffer.py`) — pure data or single-concern helpers.

## What Does Not Belong Here

- Domain decisions (which node runs next, how to classify a PR, whether a gate passes). Those
  live in `nodes/`, `pipeline/`, or `composition/`.
- Graph routing predicates — those belong in `pipeline/` or `composition/`.
- Test fixtures, test helpers, or test doubles — those belong in `tests/`.
- Business rule constants that belong in a specific stack (e.g., dotnet build flags).
- Direct database access — the orchestrator (C#) and context-service own persistence; this layer
  calls their HTTP APIs.

## `nodes/` vs `catalog_nodes/`

`factory/nodes/` holds **built-in** node implementations shipped with the factory (`score_pull_request_risk_node`,
`post_review_verdict_node`, `open_pull_request_node`, `merge_pull_request_node`,
`wait_for_approval_node`, `publish_failed_work_node`, `check_python_node`, etc.).

`factory/catalog_nodes/` holds **reusable infrastructure catalog nodes** (Docker builds, SSH/local
compose deploys, HTTP health probes, GitHub workflow triggers, agent dispatch) loaded dynamically
by `function_ref`.

In short: `nodes/` is the shipped coding-pipeline library; `catalog_nodes/` is the reusable
infrastructure action surface.

## Result & Error Contract

Top-level adapters use `Result[T] = Ok(value) | Err(error)` (see root `CLAUDE.md`) for
operations with named failure modes. Call sites use structural pattern matching:

```python
match result:
    case Ok(value): ...
    case Err(error): ...
```

Pipeline-node failures signal via `state["error"] = reason` and an early return — do not wrap
`FactoryState` in a `Result`. Programmer errors (invalid arguments, unexpected state) still
`raise`; do not swallow them.

## Observability Contract

- Use `logging.getLogger(__name__)` in every module; no print statements in library adapters.
- Log calls use structured `extra={}` placeholders — no f-strings in the message template itself.
- Every layer-boundary log line carries the relevant correlation IDs (`task_id`, `run_id`,
  `project_id`) in `extra={}` so they appear as structured fields.
- Cycle and node entry/exit are logged at `INFO`. Internal adapter steps log at `DEBUG`. Failures
  log at `ERROR` with the full exception context.
- Never convert a failure into a silent default (e.g., returning an empty string on subprocess
  error without logging).

## Naming Rules

- Modules and functions: `snake_case`. Classes: `PascalCase`. No mixing.
- Function names use capability verbs from the domain: `publish_node_started`, `create_sandbox`,
  `get_installation_token`, `run_cycle_node`. Never `handle_x`, `process_y`, `do_z`, `manage_x`.
- Workspace strategy implementations share the `create_sandbox` / `destroy_sandbox` /
  `exec_in_sandbox` surface so `agent_workspace/dispatcher.py` dispatches by mode without
  `isinstance` checks.

## Testing Rules

See `factory/tests/AGENTS.md` for test-specific conventions. This layer's testing
responsibilities:

- Each adapter (`publisher`, `agent_workspace` backends, `github_app`) must have at least one unit
  test exercising its happy path and one exercising its primary failure mode, using real-shaped
  stubs — not mock call-count assertions.
- `state.py` has no I/O and is covered by type-level and round-trip serialization tests.

## Architectural Rules

| ID                  | Rule |
|---------------------|------|
| `FACTORY-ROOT-R001` | Every top-level `.py` file stays ≤ 250 lines. Files exceeding this limit are God violations; decompose before adding features. |
| `FACTORY-ROOT-R002` | `logging` calls use structured `extra={}` placeholders only. No f-strings, `%`-interpolation, or `str.format()` in the log message template. |
| `FACTORY-ROOT-R003` | No domain decisions in top-level files. If a file branches on domain state to produce a different domain outcome, that logic belongs in `nodes/`. |
| `FACTORY-ROOT-R004` | No direct `requests` or `httpx` call outside a named adapter function. HTTP calls must be wrapped in a function whose name describes the capability. |
| `FACTORY-ROOT-R005` | Subprocess construction is centralized. No inline `subprocess.Popen` or `subprocess.run` with a shell-constructed command string scattered across files; use the sandbox exec wrapper or a named helper. |
| `FACTORY-ROOT-R006` | Workspace strategies (`agent_workspace/docker.py`, `agent_workspace/local.py`, `agent_workspace/codespaces.py`) share the same public surface (`create_sandbox`, `destroy_sandbox`, `exec_in_sandbox`, `sweep_orphaned_sandboxes`). |
| `FACTORY-ROOT-R008` | Event payloads (`publisher.py`) carry only primitive IDs and domain facts. No serialized framework types, Pydantic model instances, or `FactoryState` objects in a payload. |
| `FACTORY-ROOT-R009` | `state.py` holds only data (Pydantic models and enums). No I/O, no imports of Redis/subprocess, no behavior beyond `__getitem__`/`__setitem__` compatibility shims. |
| `FACTORY-ROOT-R010` | No bare `except Exception:` that swallows silently. Narrow the catch to the expected exception type, or re-raise after logging at `ERROR`. |
| `FACTORY-ROOT-R011` | Each top-level file owns exactly one responsibility (lifecycle, serialization, publishing, token minting — not combinations). A file that does two things is a split candidate. |
| `FACTORY-ROOT-R012` | Correlation IDs (`task_id`, `run_id`, `project_id`) appear on every `INFO`/`ERROR` log line emitted at a layer boundary. |
| `FACTORY-ROOT-R013` | No `shell=True` in any subprocess call. Commands are constructed as `list[str]` and passed to the wrapper directly. |
| `FACTORY-NO-TEMPORAL-R001` | No workflow-engine SDK imports in `factory/` — outbound HTTPS polling (`cycle_runner` / `worker_loop`) owns execution. |
| `FACTORY-ENGINE-R001` | Engine identity (the `FACTORY_ENGINE` node-env stamp and the pin's `resolved_engine`) is read only in `engines/selection.py`; everything else asks it (`engine_for_node`, `engine_of_env`, `env_selects_cli`). A pin with no stamp is refused with the requeue message, never guessed from the provider (`.semgrep/factory/engine-selection.yaml`). |
| `FACTORY-ENGINE-R002` | No absolute toolchain path literal (`/home/agent`, `/usr/local/lib/node_modules`, `pi-mcp-adapter`) outside `factory/docker/`; paths arrive as the run's `EngineToolchain` (`state["engine_toolchains"]`, `engines/node_launch.run_toolchain`). A sandboxed pi run with no toolchain raises. |
| `FACTORY-ENGINE-R003` | No engine vendor name (claude, anthropic, openai, gemini; case-insensitive, identifiers, strings and comments) in `factory/**/*.py`. Engine ids are `pi` and `cli`; the vendor's binary is registry data (`engines.cli.bin`). Carve-outs: UPPER_SNAKE environment-variable names, the pi api id `openai-completions`, and the CLI plugin manifest path. |
| `FACTORY-ENGINE-R004` | No engine vendor name in `factory/docker/Dockerfile*` or `factory/docker/engines.json`. The CLI engine's npm package is the `CLI_ENGINE_PACKAGE` build argument, valued in `docker-compose.yml`. |
| `FACTORY-SANDBOX-R004` | Direct `"docker", "exec"` invocations live exclusively in `factory/agent_workspace/docker.py` (enforced by `.semgrep/sandbox/no-direct-docker-exec.yaml`). |

## Example — Good

`github_app.py` is the target shape: one responsibility (JWT minting + token exchange), one public
function (`get_installation_token`), private helpers below it, no domain logic, HTTP noise absorbed
internally. Callers receive a token string and see nothing of JWT construction or the GitHub API
surface.
