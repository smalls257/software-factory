# Pipeline — AGENTS.md

See root `CLAUDE.md` for global principles. This file covers rules specific to the pipeline layer.

## Purpose

This layer is the **Anchor + Filter** of the factory graph model. `PipelineGraph` (`graph.py`)
defines nodes, edges, structural validation, and `resolve_next` routing for pinned Loop closures
built via `factory/composition/closure_graph.py`. Edge resolvers (`resolvers.py`) and per-step
helpers (`step_policy.py`) stay pure and substrate-free.

Graphs compose nodes by name. Resolvers decide which edge to follow. Neither concerns itself
with how nodes do their work.

## Principles at this Scale

- **Anchor** — The graph is the canonical description of what a loop cycle walks. Edge `condition`
  strings are the vocabulary; they must match business language, not code idioms.
- **Shield** — Each graph is an independent, immutable unit. Swapping a node means changing a name
  string and its resolver predicate; nothing else moves.
- **Filter** — Graph models reference node names only; they never import node functions. The routing
  layer must not know what a node does internally.
- **Buffer** — Resolvers and step policies are pure functions over `FactoryState`. No I/O, no
  environment reads, no database calls. A resolver runs identically on an airplane.
- **Sensor** — Every graph transition emits structured log output so the live execution path is
  readable without a debugger. A graph that runs silently is a Black Box.
- **Engine** — Resolvers evaluate a small set of state keys per call. If a resolver reads more
  than ~4 keys, it is probably doing two jobs; split it.

## What Belongs Here

- **Graph model** — `NodeDef`, `EdgeDef`, `PipelineGraph` in `graph.py`; structural validation and
  infra-failure escalation routing live here.
- **Edge resolvers** — pure `(state: dict) -> bool` predicates in `resolvers.py` and factory
  functions that produce them.
- **Step plumbing** — pure per-step patch application and edge-context lookup in `step_policy.py`.

## What Does Not Belong Here

- **Node implementations** — those live in `factory/nodes/`; reference them by name only.
- **I/O** — no Redis, no subprocess calls, no database access, no HTTP at module level or
  inside resolvers.
- **Worker-loop or lease orchestration** — cycle claiming and checkpointing live in
  `factory/cycle_runner.py`; pipeline graphs are ignorant of the execution environment.
- **Environment-conditional imports** — no `if env == "local": import X` blocks. Node selection
  is state-driven; environment selection is a deployment concern outside this layer.

## Result & Error Contract

Edge resolvers are pure predicates: `(state: dict) -> bool`. They return `True` or `False`.
They never raise for a routing decision — a resolver that raises is a programmer error (graph
bug), not a recoverable outcome.

When a resolver factory has named validation failure modes a caller needs to branch on, use the
project `Result` type per `CLAUDE.md`:

```python
type Result[T] = Ok[T] | Err

def require_classification(value: str) -> Result[Callable[[dict], bool]]:
    if not value:
        return Err("classification value must not be empty")
    return Ok(lambda state: (state.get("pr_classification") or "needs_human_review") == value)
```

`PipelineGraph.resolve_next` raises `RuntimeError` when no edge matches — this is a graph
definition bug, not a recoverable routing failure. Do not catch it in this layer.

## Observability Contract

Every graph transition must emit a log entry at `INFO` level at the call site in `resolve_next`,
not inside individual resolvers. No f-strings in log messages.

## Naming Rules

- **Edge resolvers** are domain verbs describing the condition they detect:
  `gate_passed`, `feedback_exhausted`, `pr_already_merged`.
  Never `handle_edge`, `next_step`, `check`, `process`.
- **Edge `condition` strings** are human-readable business phrases:
  `"error, retries left"`, `"PR created"`, `"rejected, max feedback"`.
  These strings appear verbatim in log output; they are observable documentation.

## Testing Rules

- **Graph validation & `resolve_next` tests** (`test_pipeline_graph.py`) verify structural checks
  and routing behavior across `PipelineGraph`.
- **Edge resolver unit tests** (`test_resolvers.py`) exercise each resolver with real-shaped state
  dicts — not mocks. Cover boundary conditions (`attempt == max`, `attempt == max + 1`).
- No test asserts on resolver call counts. Assert on the returned node name or logged transition.

## Architectural Rules

| ID                      | Rule |
|-------------------------|------|
| `FACTORY-PIPELINE-R001` | Graph definitions are declarative `PipelineGraph(...)` values with no imperative mutation after construction. |
| `FACTORY-PIPELINE-R002` | Pipeline modules reference node names as string literals only. They must not import or call node implementation functions. |
| `FACTORY-PIPELINE-R003` | Edge resolvers are pure functions: no I/O, no mutation of state, no reads from global mutable variables or environment variables. |
| `FACTORY-PIPELINE-R004` | Edge resolver signature is `(state: dict) -> bool`. Factories that produce resolvers return `Callable[[dict], bool]`. |
| `FACTORY-PIPELINE-R005` | Resolver cyclomatic complexity ≤ 10. A resolver that branches on more conditions than that is doing two jobs; extract a named helper. |
| `FACTORY-PIPELINE-R006` | Graph models are frozen (`ConfigDict(frozen=True)`). No runtime mutation after construction. |
| `FACTORY-PIPELINE-R007` | No resolver writes to, appends to, or deletes from `state`. Resolvers read state; nodes write it. |
| `FACTORY-PIPELINE-R008` | Every conditional `EdgeDef` carries a `condition` string in business language. |
| `FACTORY-PIPELINE-R009` | Pipeline modules do not own node logic or I/O setup. |
| `FACTORY-PIPELINE-R010` | No `if env == "local"` or environment-conditional imports anywhere in this layer. |
| `FACTORY-PIPELINE-R011` | `PipelineGraph.resolve_next` is the single call site for edge resolution. Callers must not iterate `graph.edges` themselves to pick a target. |
| `FACTORY-PIPELINE-R012` | No f-strings or string concatenation in log messages. |
