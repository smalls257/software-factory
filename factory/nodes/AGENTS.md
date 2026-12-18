# Nodes — AGENTS.md

See root `CLAUDE.md` for global principles. This file covers rules specific to the nodes layer.

## Purpose

Nodes are the **Shield** of the factory pipeline: atomic, independently replaceable units of
pipeline work. One node, one capability. A node should read like a short story about one step
of the factory — what was decided and why — not a tour of the implementation.

The pipeline graph (`factory/pipeline/` and `factory/composition/closure_graph.py`) wires nodes
together. Nodes know nothing about each other.

## Principles at this Scale

- **Anchor** — The node function name and docstring state the business capability in plain
  language. A reader should understand *what the step does for the factory* without reading the
  implementation.
- **Shield** — Each node is independently swappable. Adding a new node requires no changes to
  any other node; only the loop graph changes.
- **Filter** — Inline `subprocess.run(...)`, `httpx.post(...)`, and git shell calls live in
  named private helpers (`_has_factory_commits`, `commit_and_push`). The public function body
  reads in terms of the domain, not the wire protocol.
- **Buffer** — Nodes do not import infrastructure directly in their public body. Config and
  tokens are injected or fetched through named adapters. A node's core logic must be callable
  without a live GitHub connection in unit tests.
- **Sensor** — Every node logs structured events with correlation IDs on entry and on every
  decision branch. Failure is visible at `WARNING` level before the node returns. No silent
  discards.
- **Engine** — Nodes do not re-derive data already computed upstream. Work once; carry the
  result in `FactoryState`.

## What Belongs Here

- One `async def node_name(state: FactoryState) -> FactoryState` (or `-> dict[str, Any]`
  returning a state patch) per capability.
- Private helpers — functions prefixed `_` that are used only by that node. If two nodes
  share a helper, it moves to `_shared.py`.
- Stack-specific check nodes (`check_python.py`, `check_go.py`, `check_typescript.py`,
  `check_dotnet.py`) when the toolchain capability warrants a dedicated unit.

## What Does Not Belong Here

- **Graph routing** — conditional edges, entry points, and graph assembly live in
  `factory/pipeline/` and `factory/composition/`.
- **Cycle lease management** — lease heartbeats, checkpoints, and step execution live in
  `factory/cycle_runner.py` and `factory/node_executor.py`.
- **Sandbox lifecycle** — container creation, workspace provisioning, teardown.
- **Cross-node calls** — nodes never call other node functions. Composition is the loop graph's job.
- **Long-lived waiting state** — the revision loop is ephemeral; nodes run once and return.

## Result & Error Contract

Node signature:

```python
async def node_name(state: FactoryState) -> FactoryState
# or the synchronous dict-patch variant:
def node_name(state: FactoryState) -> dict[str, Any]
```

- **Business failures** surface by setting `state["error"]` (or returning `{"error": reason}`) and
  returning early. Nodes never raise for expected-failure outcomes.
- **Programmer errors** (missing required state keys, invalid state shape) may raise — these
  represent broken pipeline wiring, not runtime conditions.
- For internal helpers with multiple named failure modes, use `Result[T] = Ok(value) | Err(error)`
  per `CLAUDE.md` with structural pattern matching at the call site.
- Never return `None` or an empty dict to signal failure; always include the `"error"` key.

## Observability Contract

- Log at `INFO` on node entry with `task_id`, `run_id` (or `session_id`), and node name as
  structured extras — no f-string interpolation in the log *message* itself.
- Log at `INFO` on meaningful decision points (e.g. classification outcome, verdict, retry count).
- Log at `WARNING` whenever setting `state["error"]` — include the reason.
- Every Redis event emitted by a node carries the correlation IDs from state (`task_id`,
  `run_id`, `session_id`). No anonymous events.

```python
# Correct
logger.info("coder started", extra={"task_id": state.get("task_id"), "attempt": attempt})
logger.warning("coder cannot proceed: %s", output.blocker)

# Forbidden
logger.info(f"coder started task {state['task_id']}")
```

## Naming Rules

- Files named by capability: `post_review_verdict.py`, `score_pull_request_risk.py`, `merge_pull_request.py`.
- The public node function matches the file name: `post_review_verdict_node`,
  `score_pull_request_risk_node`.
- Private helpers use `_snake_case`: `_has_factory_commits`, `_semantic_classify`.
- Capability verbs in the domain language: `review_pr`, `score_pull_request_risk`, `publish_failed_work`.
  Never `handle_coder`, `process_state`, `do_thing`.

## Actions

A module that a loop can call as `action:<name>@<version>` is an **action**. Its file name is its
action name. Rules for actions (names and titles follow `docs/starter-library.md`):

- Export `ACTION`, an `ActionDescriptor` (`factory/action_descriptor.py`): name, version, title,
  a description with "Use when" and "Do not use", `reads`, `writes`, and `entry`.
- After any change run `python scripts/gen_action_manifests.py`. It rewrites
  `context-service/src/seed_data/actions/<name>.json`. `--check` exits 1 when a manifest has drifted from its module.
- A change to an action's content needs a version bump in `ACTION`. The generator refuses to
  rewrite a version whose content hash changed ("bump the version of <name>").
- A `check_*` action uses `factory.checks` (`run_steps`, `conclude`, `to_state_patch`). It never
  reads the worker's disk (no `pathlib.Path(workspace)`, no `os.path`); every probe goes through
  `exec_fn`. It writes `check_outcome` (`passed`, `failed` or `could_not_run`), and only a
  `check_*` action does.
- A check ships three fixture folders under `factory/tests/checks/fixtures/<check>/`: `good`
  (must pass), `bad` (planted bug, must fail) and `empty` (must be `could_not_run`).
- Names: lowercase words joined by `_`, at least two words. Run `python scripts/lint_library_names.py`.

Current actions in this folder: `check_code_quality`, `check_dotnet`, `check_go`, `check_python`,
`check_typescript`, `commit_and_push`, `merge_pull_request`, `open_pull_request`,
`post_review_verdict`, `publish_failed_work`, `score_pull_request_risk`, `wait_for_approval`.
`deploy_smoke.py` is not an action. The coder, test-writer and reviewer recipe nodes were removed;
agents do that work as pinned agent nodes, not as node modules.

## Testing Rules

- Unit tests live in `factory/tests/` or `factory/tests/nodes/`.
- Test doubles for git, GitHub, and Redis return real-shaped data (stubs, not mocks).
  Tests that assert on mock call counts are testing the wrong thing.
- Minimum coverage per node: one happy-path test asserting the correct state patch; one test
  asserting `state["error"]` is set on a failure path.
- No network calls in unit tests. Patch at the named adapter boundary, not deep in httpx.

## Architectural Rules

| ID                   | Rule |
|----------------------|------|
| `FACTORY-NODES-R001` | A node file exposes exactly one public function — the node entry point — plus private `_helpers`. |
| `FACTORY-NODES-R002` | The node entry point signature is `(state: FactoryState) -> FactoryState` or `-> dict[str, Any]`. No additional required parameters; config is injected or fetched via named adapters. |
| `FACTORY-NODES-R003` | A node file is ≤ 200 lines. Exceeding this is a symptom of a second responsibility; extract it. |
| `FACTORY-NODES-R004` | The public node function body is ≤ 30 lines. Everything longer becomes a named private helper. |
| `FACTORY-NODES-R005` | A node does not import another node. Composition is the pipeline graph's job. |
| `FACTORY-NODES-R006` | A node does not import cycle-runner or worker-loop substrate modules. |
| `FACTORY-NODES-R007` | Business failures are signaled by returning `{"error": reason}` or setting `state["error"]`. Nodes do not raise for expected-failure outcomes. |
| `FACTORY-NODES-R008` | Every I/O call (git, GitHub API, LLM API, Redis) is wrapped in a named private helper. No inline `subprocess.run(...)` or `httpx.post(...)` in the public function body. |
| `FACTORY-NODES-R009` | Every node logs structured events with correlation IDs (`task_id`, `session_id`) on entry and on any `state["error"]` path. Log messages use `%s` placeholders, never f-strings. |
| `FACTORY-NODES-R010` | No bare `except Exception:` that logs and returns a default. Either narrow the exception type to what is genuinely expected, or re-raise. Swallowing exceptions hides decay. |
| `FACTORY-NODES-R011` | Nodes do not read `os.environ` directly in their public body. Environment-dependent values are fetched through named adapter functions (`agent_env_overrides`, `get_installation_token`). |
| `FACTORY-NODES-R012` | Nodes do not mutate `state` in place and return the same object. Return a dict patch or a new `FactoryState`; the pipeline layer merges it. |

## Example — Good

`factory/nodes/post_review_verdict.py` is the target shape: one public function
(`post_review_verdict_node`), the GitHub review mechanics behind named helpers in
`review_submission.py`, and failures surfaced via `{"error": ...}` returns.

A module with no node entry point (`review_submission.py`, `pull_request_risk_comments.py`,
`quality_*.py`) holds the mechanics one node needs and is not a node itself.
