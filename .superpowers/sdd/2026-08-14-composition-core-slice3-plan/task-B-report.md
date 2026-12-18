# Task B — converge `factory/internal_sdk` into `sdk/src/factory_sdk` (D3 + D4)

## Summary

`factory/internal_sdk` is deleted. Everything it contained now lives under
`sdk/src/factory_sdk` (pip-installable `factory-sdk`), split into a
dependency-light `dsl/` half and a loader/HTTP half. `@loop_template` and
`@project_loop` are gone — merged into `@loop` (with a new `loop.phases(...)`
builder) and renamed to `@trigger` respectively. `@lifecycle` is unrenamed.
Every starter-kit importer is re-pointed and its targeted tests pass. The
starter kit — `factory/loop_templates/standard_sdlc.py` and
`factory/examples/lifecycles/bookshelf_plan.py` — was published live through
`factory_sdk`'s CLI against the running context-service (port 8090); output
below.

## Importer inventory (pre-task) and post-state

`grep -rln "internal_sdk" --include='*.py' .` before this task returned:

| File | Post-state |
|---|---|
| `factory/__init__.py` | re-points `from factory_sdk.dsl import node, catalog, graph` |
| `factory/e2e/fixtures/lifecycles/bookshelf_dev_deploy_failmode.py` | `from factory_sdk.dsl.lifecycle import ...` |
| `factory/e2e/test_slice.py` | same |
| `factory/e2e/test_bookshelf_dev_deploy.py` | subprocess call re-pointed to `python -m factory_sdk.cli publish-lifecycle` |
| `factory/examples/lifecycles/bookshelf_dev_deploy.py`, `bookshelf_dev.py`, `bookshelf_loop.py`, `bookshelf_observe.py`, `bookshelf_plan.py`, `bookshelf_qa.py`, `bookshelf_release.py` (7 files) | import path only — `@lifecycle` unrenamed |
| `factory/internal_sdk/*` (`__init__.py`, `cli.py`, `loop_template.py`, `project_loop.py`, `catalog.py`, `client.py`, `expr.py`, `graph_builder.py`, `lifecycle.py`, `node.py`, `payload.py`, `phase_names.py`, `phase_signals.py`, `AGENTS.md`) | package deleted; content moved/renamed into `sdk/src/factory_sdk/{dsl/,client.py,auth.py}` |
| `factory/lifecycles/intake.py` | import path only |
| `factory/lifecycles/localhost_deploy.py` | import path only (found by grep, not in the brief's explicit list — included anyway; it is starter-kit content) |
| `factory/loop_templates/standard_sdlc.py` | rewritten: `@loop_template` → `@loop` + `loop.phases(...)` |
| `factory/tests/internal_sdk/*` (7 files) | moved into `factory/tests/sdk/`, imports/decorator names updated |
| `factory/tests/sdk/*` (14 files touched) | import paths updated; 4 CLI test files (`test_cli_lifecycle.py`, `test_cli_loop_templates.py`, `test_cli_project_loop.py`, `test_cli_trigger.py`, `test_cli.py`) ported from argparse `main(argv)` invocation to `click.testing.CliRunner` |
| `scripts/ratchet/check.py` | **unchanged** — its regex patterns reference the dead `factory.internal_sdk.*` import strings on purpose, as a permanent-zero guard against resurrection; see "Ratchet" below |
| `scripts/tests/test_guardrail_rules_fire.py` | unchanged — its fixtures assert `check.py`'s regexes fire on those same literal (now-legacy) strings; still correct |
| `sdk/src/factory_sdk/loop.py`, `sdk/tests/test_loop_dsl.py` | moved/updated (own-package matches, not real imports) |

Two files grep also caught mid-task that were **not** in the brief's explicit
list, both genuine runtime imports, both fixed: `factory/lifecycles/localhost_deploy.py`
and the subprocess invocation inside `factory/e2e/test_bookshelf_dev_deploy.py`.

## The DSL/loader seam

`sdk/src/factory_sdk/dsl/` — 13 modules, all producing dicts, all
`httpx`/`temporalio`/`redis`/`asyncpg`-free: `loop.py`, `phase.py`,
`trigger.py`, `lifecycle.py`, `blueprint.py`, `blueprint_node.py`,
`inline_node.py`, `catalog.py`, `graph_builder.py`, `payload.py`, `expr.py`,
`phase_names.py`, `phase_signals.py`.

Loader/HTTP half stays one level up: `cli.py` (click), `client.py` (httpx,
moved from `internal_sdk/client.py`), `publish.py` (httpx), `auth.py` (new —
a `factory`-independent copy of `factory._orchestrator_auth`, since
`factory_sdk` cannot depend on the `factory` package it is imported by).

**Enforcement test:** `sdk/tests/dsl/test_no_runtime_dependencies.py`. It
`ast`-parses every `.py` file under `dsl/` and asserts none imports
`httpx`/`temporalio`/`redis`/`asyncpg`, directly or via `from x import y`.
Scanning the whole directory *is* the transitive walk — a DSL module that
imports another DSL module which imports httpx is still caught because the
second module's file is scanned too.

**Prove-it-can-fail**, done for real against a live DSL module (not just the
scanner's own unit test):
```
$ echo "import httpx  # TEMP: prove-it-can-fail injection" >> sdk/src/factory_sdk/dsl/lifecycle.py
$ .venv/bin/python -m pytest sdk/tests/dsl/test_no_runtime_dependencies.py::test_dsl_modules_have_no_runtime_dependencies -v
FAILED ... AssertionError: DSL modules must stay dependency-light (no httpx/temporalio/redis/
asyncpg) — offending imports found: {'lifecycle.py': {'httpx'}}
$ # reverted the line
$ .venv/bin/python -m pytest sdk/tests/dsl/ -v
3 passed
```
RED confirmed, then reverted to GREEN. The test also ships its own
prove-it-can-fail case (`test_prove_the_check_can_fail`) that injects
`import httpx` into a throwaway shadow file so the regression guard survives
in CI without needing to re-inject into real source each time.

## Where `@loop_template` and `@loop` disagreed — existing `@loop` won

Recorded in `factory_sdk.dsl.loop.PhaseGraphExpr`'s docstring and mirrored
here:

1. **Node granularity.** `dag()`'s nodes are catalog leaf refs
   (`kind:name@version`) that context-service's `pin_resolver` walks into a
   pin closure *today*. A phase's `lifecycles=[...]` refs a whole sub-graph —
   true loop-nesting is design D5 / plan phase C1-C3, not this task. So a
   `loop.phases(...)`-built Loop **publishes** (POST `/loops` accepts
   `graph: dict | list | None`, unvalidated) but is **not pin-cuttable**
   yet. `dag()` loops are both. This is a real capability gap the merge
   surfaced, not something invented — it is the same gap the plan's own
   ledger already named for C1-C3.
2. **`on_failure` routing.** A phase can route back to an earlier phase
   (`standard_sdlc`'s `validate → develop`). `dag()` has no such concept —
   it only ever advances or halts (C4's failure-halting default). Preserved
   verbatim in the phase payload for when a Phase-C interpreter reads it;
   not translated into a `dag()` edge, because there is no faithful
   translation.
3. **Edge semantics.** `dag()` gates every edge on
   `{"op":"is_null","field":"error"}` (C4). `loop.phases()` carries no such
   default — each phase's own `gate` config *is* its advancement condition,
   exactly as `@loop_template` worked pre-merge. Not unified, because
   unifying them would have silently changed `@loop_template`'s behaviour —
   forbidden by the task's own guardrail ("do not change `@loop`'s
   behaviour" cuts both ways: don't let the merge change what phases meant
   either).
4. **`change_summary`.** `@loop_template` payloads carried a required
   `change_summary` string. `LoopDefinition` (context-service's wire model,
   `context-service/src/models/__init__.py:639`) has no such field. It has
   no home post-merge and is **dropped** — not silently swallowed into
   `description` or invented as a client-only field that would never reach
   the server. `factory/tests/sdk/test_loop_phases.py` documents this
   explicitly instead of asserting it.
5. **`.repeat()` was deliberately not invented.** `cycle_config` (old
   `max_cycles` etc.) maps onto `LoopDefinition.repeat_config` — a field
   that already existed (migration 044) — via a `repeat_config=` kwarg on
   `loop.phases(...)`, not via a new `.repeat()` chain method. The plan's own
   ledger (Task A5) says `.repeat()` arrives in Phase C; adding it now would
   have been unilateral invention ahead of that gate.
6. **Slots → params.** `slot()`/`SlotBuilder` (loop_template.py) fold into
   `LoopDefinition.params` (already a field, typed `dict | list`) as a list
   of slot payload dicts. Clean 1:1 mapping, no disagreement.

Nothing forked a second decorator. `@loop` is the only Loop-authoring entry
point; `loop.dag()` and `loop.phases()` are two ways to build the graph it
carries.

## CLI verbs folded in

Argparse → click, same verb names except `run-graph` (see below):
`publish-lifecycle`, `publish-loop` (now targets `@trigger` builders;
verb name unchanged even though the decorator it targets was renamed — the
endpoint, `/api/project-loops`, is unchanged), `trigger` (lifecycle-run
request — unrelated to the `@trigger` decorator despite the shared word),
`loop` (cycle start/status/pause/resume/history — kept as `loop` rather than
renamed to avoid colliding with the `trigger` command above), `loop-templates`
(`list`/`show`/`diff` only).

**`loop-templates publish` was dropped, not ported.** `@loop_template` no
longer exists as a decorator (D3), so there is nothing that would ever set
`__loop_template_name__` for that subcommand to discover — porting it would
have produced a command that always fails, which is worse than removing it.
Documented in `loop_templates_group`'s docstring in `cli.py`.

**`run-graph` is new**, not in the task's named verb list. The pre-merge
`factory.internal_sdk.cli run` verb (submit a raw inline-node/catalog-ref
`Graph` script to `POST /api/runs`) was not in the brief's explicit fold-in
list, but its supporting code (`client.py`, `graph_builder.py`, `payload.py`)
*was* moved into `factory_sdk`, and 4 existing tests
(`factory/tests/sdk/test_cli.py`, `test_e2e_sdk_submission.py`) depended on
it. Dropping the CLI verb silently would have been a real capability
regression for anyone using it. Added as `run-graph` (not `run` — that name
was already taken by `factory_sdk`'s own pre-existing blueprint-submission
command) and ported the tests to it.

Test seams (`_publish_transport`, `_trigger_transport`,
`_loop_templates_transport` module-level swappable `httpx.BaseTransport`)
were carried forward unchanged in shape from the pre-merge argparse CLI so
the ported tests only needed an invocation-style change
(`cli.main([...])` → `CliRunner().invoke(cli.main, [...])`), not a new
mocking strategy.

## A real bug the merge surfaced and fixed

`sdk/src/factory_sdk/node.py` (blueprint's `NodeDefinition`/`node()`) and
`factory/internal_sdk/node.py` (the `@node` inline-pipeline-node decorator)
are two *different* functions that happened to share a filename. Moving both
into `factory_sdk/dsl/` under the same name (`node.py`) created a live bug:
Python always rebinds a package's attribute to a submodule the moment that
submodule is imported anywhere, so `factory_sdk.dsl.node` (meant to be the
inline-node **function**, re-exported by `dsl/__init__.py`) got silently
clobbered back to the **module** object the instant anything did
`from factory_sdk.dsl.node import NodeDefinition` elsewhere in the same
process (e.g. `blueprint.py`, or `factory_sdk/__init__.py` itself). Any code
doing `from factory import node` and then `@node(...)` got
`TypeError: 'module' object is not callable` — caught by
`factory/tests/sdk/test_cli.py`'s `run-graph` test, which builds exactly
that script. Fixed by renaming the blueprint module to
`dsl/blueprint_node.py`; the inline-node decorator kept the name `node.py`
→ `dsl/inline_node.py` (both renamed for clarity, no name left ambiguous).
Real find, real fix, not hypothetical — reproduced with a plain three-line
script before renaming, confirmed gone after.

## Ratchet

`scripts/ratchet/check.py`'s `frozen_mechanism_callers` metric (roots:
`factory/`, patterns: `@lifecycle(`, `@loop_template(`, `@project_loop(`,
plus the three `factory.internal_sdk.*` import-line regexes) dropped from
**60 → 22** after this task (measured, not assumed — `@loop_template(` and
`@project_loop(` now match zero call sites anywhere, and the three
`factory.internal_sdk.*` import patterns match zero real imports; the
surviving 22 are legitimate, unrenamed `@lifecycle(` call sites). Baseline
lowered via `--update` (never raises, by the script's own design). Other
metrics also dropped incidentally (`modules_importing_blueprints_common`
19→18, `legacy_registry_get_by_name_sites` 36→34,
`gate_module_return_none_sites` 2→0) — pre-existing drift from other work
already on this branch, not caused by this task, but the ratchet only ever
lowers so it was safe and correct to capture in the same `--update` run.

The regex patterns themselves (referencing `factory.internal_sdk.lifecycle`
etc.) were left unchanged deliberately: they now function as a permanent
zero-count guard against `internal_sdk` being resurrected, which is a
better property than deleting them. `scripts/tests/test_guardrail_rules_fire.py`
still exercises them against the same literal fixture strings and passes.

## Live starter-kit publish (the "same door" proof)

context-service is live on 8090 (`software-factory-context-service-1`),
API key read from the container env (`CONTEXT_SERVICE_API_KEY`).

```
$ export CONTEXT_SERVICE_API_KEY=$(docker exec software-factory-context-service-1 printenv CONTEXT_SERVICE_API_KEY)

$ .venv/bin/python -m factory_sdk.cli publish factory/loop_templates/standard_sdlc.py --context-service-url http://localhost:8090
Publishing loop 'standard-sdlc' to http://localhost:8090 ...
Published: standard-sdlc@1 (loop_version_id=7e6c1e41-7fdf-4c8e-9b83-614e7c6d26b3)

$ .venv/bin/python -m factory_sdk.cli publish factory/examples/lifecycles/bookshelf_plan.py --context-service-url http://localhost:8090
Publishing lifecycle 'bookshelf_plan' to http://localhost:8090 ...
Published: bookshelf_plan (id=2baa3687-9093-481d-b0b7-bdd87ceac3a1)

$ # idempotency check — republish identical content
$ .venv/bin/python -m factory_sdk.cli publish factory/loop_templates/standard_sdlc.py --context-service-url http://localhost:8090
Publishing loop 'standard-sdlc' to http://localhost:8090 ...
Published: standard-sdlc@1 (loop_version_id=7e6c1e41-7fdf-4c8e-9b83-614e7c6d26b3)   # same version, same id
```

Same `factory publish FILE` verb for both — a `@loop` file and a `@lifecycle`
file — dispatched by which decorator each actually uses, no separate tool
per file type. `GET /loops/standard-sdlc` confirms the published `graph`
carries the phase structure faithfully (5 phases, `develop`'s `on_failure`
routing, gate configs) — content preserved exactly.

## Tests

```
.venv/bin/python -m pytest sdk/tests/ factory/tests/sdk/ -v          -> 247 passed, 1 skipped (integration, no worker/orchestrator up)
.venv/bin/python -m pytest factory/tests/test_config_parity.py -v    -> 8 passed
.venv/bin/python -m pytest factory/tests/test_function_loader.py factory/tests/temporal_activities/ -q   -> 52 passed
(context-service venv) pytest tests/test_blueprint_router.py -q      -> 20 passed
scripts/tests/test_guardrail_rules_fire.py                            -> 20 passed
semgrep scan --config .semgrep/sdk-runtime/ sdk/                      -> 0 findings
semgrep scan --config .semgrep/factory/ <touched factory/ paths>      -> 0 findings
```

## Shims

None left. No compatibility alias for `factory.internal_sdk` was created —
the package is deleted outright, every importer re-pointed. The one thing
that looks shim-shaped, `sdk/src/factory_sdk/auth.py`, is not a shim for
`factory._orchestrator_auth` — it is a deliberate, permanent, independent
copy, because `factory_sdk` (a separately pip-installable package) cannot
depend on `factory` (the thing that depends on it). Both implement the same
one-function contract by hand; documented in `auth.py`'s own docstring as
the reason, not a TODO.

## Known follow-ups (not fixed here, out of this task's scope)

- `.semgrep/factory/FACTORY-FROZENMECH-R001`'s exclude-pattern list still
  names `factory/internal_sdk/` (now nonexistent) alongside
  `factory/lifecycles/`, `factory/loop_templates/`, `factory/examples/`,
  `factory/e2e/`, `factory/tests/`. It is inert (matches nothing, no false
  negative introduced — the rule's *include* scope is `factory/`-wide and
  the surviving excludes still cover every real starter-kit path), but it is
  a stale reference worth a follow-up cleanup.
- `loop.phases(...)`-authored Loops are publishable but not yet
  pin-cuttable (see disagreement #1 above) — expected, gated on plan phase
  C1-C3, not a defect of this task.
