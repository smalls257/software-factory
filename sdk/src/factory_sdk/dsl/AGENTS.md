# factory_sdk.dsl — AGENTS.md

See root `CLAUDE.md` for global principles. This file covers rules specific to the
DSL half of `factory_sdk`: the `@loop` authoring surface.

## Purpose

This is the **author-facing surface** for defining loops (flat DAGs and
phased/repeating loops). It translates human-readable builder patterns into
context-service-compatible payloads. The DSL defines what a Loop IS; the
orchestrator and context-service decide how it RUNS and is resolved.

DSL code is never executed at runtime inside the factory worker or the
orchestrator. It runs at publish time (via `factory publish`) and at test
time. The output is JSON payloads posted to context-service.

## Principles at this Scale

- **Anchor** — Builder method names are domain verbs: `phase()`, `loop.dag()`,
  `loop.phases()`. A definition reads as a description of what the loop does.
- **Shield** — Each builder (`PhaseBuilder`, `GraphExpr`) is self-contained;
  `loop.phases()` does not change `loop.dag()`.
- **Filter** — Authors write `agent("coder@1")`, not the wire shape the
  resolver walks. The wire format is hidden.
- **Buffer** — This package (`factory_sdk.dsl`) has no HTTP calls, no Redis, and no
  database client imports. It produces dicts. `factory_sdk/publish.py` and
  `factory_sdk/client.py` handle talking to context-service and orchestrator.
  Enforced by `sdk/tests/dsl/test_no_runtime_dependencies.py`, which walks
  every module in this directory's imports.
- **Sensor** — Validation errors are raised at build time with clear messages naming the
  violation. No silent defaults.
- **Engine** — DSL code runs once at publish time. Clarity and correctness are everything.

## What Belongs Here

- `loop.py` — `@loop` decorator, `loop.dag()` (flat DAG) and `loop.phases()`
  (phased/repeating).
- `phase.py` — `PhaseBuilder`/`phase()`/`gate` namespace/`convergence()`/
  `slot()`/`SlotBuilder`, used by `loop.phases()`.
- `expr.py` — AST builders for the scripted gate.
- `phase_names.py` / `phase_signals.py` — canonical name constants mirrored
  against the C# orchestrator; keep both sides in lockstep.

## What Does Not Belong Here

- Runtime execution logic — that belongs in `factory/` nodes or catalog nodes.
- Orchestrator/context-service API calls — `factory_sdk/publish.py` and
  `factory_sdk/client.py` handle HTTP; builders in this directory produce only dicts.
- Agent recipe content — recipes are YAML in `factory/recipes/`.
- Loop definitions — those are author files, e.g. `starter-kit/loops-src/` and `starter-kit/examples/loops-src/`.

## Node Reference Schemes

`loop.dag()` nodes are `kind:name@version` refs (`agent`, `action`, `gate`, `loop`);
the name and version are validated at build time. Whether the referenced entry
exists is resolved at pin time by context-service, not here.

## Compilation Contract

`loop.to_dict()` returns the payload `POST /loops` accepts. Field names,
nesting, and types must match context-service's `LoopDefinition` exactly. The
CLI posts this payload directly; there is no intermediate transform.

`loop.phases(...)`'s output (`PhaseGraphExpr`) is embedded as `LoopDefinition.graph`
without server-side shape validation — POST /loops accepts `graph: dict | list |
None` — so a phased loop publishes today while pin-cutting targets flat DAGs
(see `loop.py`'s `PhaseGraphExpr` docstring).

## Architectural Rules

| ID              | Rule |
|-----------------|------|
| `SDK-R001`      | Builders produce plain dicts. No Pydantic models, no dataclasses in the output. Context-service deserializes from JSON; the DSL must not couple to its model classes. |
| `SDK-R002`      | Every node ref is `kind:name@version`; a malformed ref raises `ValueError` at build time. |
| `SDK-R003`      | Wire-format translation lives in `to_dict()`/`to_payload()` only; builders do not serialize on the side. |
| `SDK-R004`      | `to_dict()` validates graph integrity before returning: entry node exists, all edge endpoints exist, no orphaned nodes. |
| `SDK-R005`      | No HTTP calls in this directory. `factory_sdk/publish.py` and `factory_sdk/client.py` own all I/O. |
| `SDK-R006`      | Condition keys in `edge()` are validated against the canonical set (`always`, `success`, `error`, `attempt_lt`, `attempt_lte`). Keep in lockstep with orchestrator `EdgeEvaluator.cs`. |
| `SDK-R007`      | `@loop` sets a discoverable `_loop_def` attribute so the loader can find it via module inspection. |
| `SDK-R008`      | No module in this directory imports runtime network or database libraries, transitively or directly. Enforced by `sdk/tests/dsl/test_no_runtime_dependencies.py`. |

## Testing Rules

- Every builder method gets a unit test in `sdk/tests/dsl/` (or `factory/tests/sdk/`
  for tests not yet relocated).
- Compilation tests assert on the exact wire-format dict shape — field names, nesting, types.
- Validation tests assert `ValueError` for: malformed refs, duplicate node IDs, missing
  entry nodes, invalid condition keys, orphaned edge endpoints.

## Function Loader (cross-link)

The publish-time builder lives here; the dotted-path callable loader lives at
`sdk/src/factory_sdk/runner/loader.py`. The two never import each other.
