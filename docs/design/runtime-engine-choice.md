# Run-time engine choice

Status: proposed design, no code changed. Written 2026-12-16 against `feat/todo-showcase` at
`34564509` plus the uncommitted working-tree changes listed in section 9. Revised the same day
after the user answered the open questions; section 10 records the answers and what they changed.

Engine ids used throughout: `pi` and `cli`. Vendor and product names appear only where this
document quotes a file that already carries them.

---

## 1. Summary

Today the engine an agent runs on is a side effect of which provider row its published version
names. That makes one decision ("run this on the other engine") cost three new agent versions and a
new loop. This is a **Distributed Monolith**: a small change needs edits in N published artifacts.
The Principle at stake is **Shield**, so "fixed" means the engine can be swapped without any
published artifact changing.

The design in one paragraph: the engine becomes a **placement** decision, like the sandbox mode. It
is chosen per run (request, then project default, then a platform default per sandbox mode),
written into the run's loop params, and stamped on every agent node when the pin is cut, so the
content hash covers it. Agent definitions describe **what** the agent may do (capabilities, submit
contract, read-only paths) and never **how** an engine does it. Provider records say which engines
they can serve. Sandboxes say which engines they can run. Anything that cannot honor the choice
**refuses with a named cause**; nothing ever picks a different engine on its own.

One rule organizes every decision below:

> **Choices pick an engine. Constraints only refuse.** A constraint that picks is a Silent Fallback.

---

## 2. Verified facts the design rests on

Checked in this session. File references are to the working tree.

| # | Fact | Where |
|---|------|-------|
| F1 | The engine has **four** inputs, none recorded in the pin: the `PI_PROVIDER` value, `FACTORY_AGENT_BACKEND`, `FACTORY_AUTH_MODE=ambient_sso` with no base URL, and the process-global `get_backend()`. | `factory/agent_backend.py::should_use_claude_code` |
| F2 | Run params that are not loop slots already ride in `bound_params` (`sandbox_mode`, `stack`, `reset_to_sha`, `execution_trust`), and `bound_params` is inside the closure that is hashed. `_STORED_CLOSURE_KEYS` drops it from the stored closure only after hashing. | `context-service/src/core/pin_resolver.py::resolve_closure`, `pin_repository.py::cut_pin`, `factory/cycle_checkpoint.py` |
| F3 | The pin is cut twice from the same params: at submit (`SubmissionResolver`) and when the task starts (`TaskRunStarter`, from `task.LoopParamsJson`). A requeue re-cuts from the stored params. | `orchestrator/.../Application/Runs/` |
| F4 | `sandbox.default_mode` is stored by the orchestrator but only the Studio reads it (as a form prefill). API callers get the worker's `FACTORY_SANDBOX_MODE` instead, which no pin records. Project `SlotOverrides` are likewise a prefill only. | `SettingsController.cs`, `frontend/.../useFormValues.ts`, `factory/pipeline_setup.py` |
| F5 | The neutral tool list already exists: `skills.tools` is on the wire and wins over `skills.pi_tools`; `tool_policy.py` maps neutral names to each engine and raises on an unmappable name. | `context-service/src/models/agent_wire.py`, `factory/generic_agent_setup.py::generic_pi_cfg`, `factory/agents/tool_policy.py` |
| F6 | The two engines validate a report against **different schemas**. `pi` uses the TypeBox schema in the per-agent extension. The CLI engine uses `output_contract.schema` if present, else a permissive model, and its MCP server checks only `required` and `enum`. | `factory/extensions/src/coder.ts`, `factory/generic_agent_setup.py::prepare_generic_agent`, `factory/mcp_servers/role_submit_mcp.py` |
| F7 | A second submit is rejected under `pi` and silently overwrites the first under the CLI engine. | `coder.ts` (`firstReport`), `role_submit_mcp.py::_call_submit_tool` |
| F8 | Bounded bash exists only for `pi`. The CLI engine runs with its own defaults; nothing sets its bash bounds, and those keys are not in `_SANDBOX_FORWARDED_KEYS`. | `factory/extensions/src/common/bounded_bash.ts`, `factory/agents/backends/_claude_env.py` |
| F9 | `bounded_bash.ts` names `factory/agents/backends/bounded_shell.py` as its "source of truth" and says the constants are "hand-kept equal". That file does not exist (the Python bounded runner is `factory/isolation/bounded_run.py`, with different content). | `bounded_bash.ts` header |
| F10 | **Read-only paths are enforced under the CLI engine.** See section 2.1. | `factory/generic_agent_runner.py`, `factory/locked_paths.py` |
| F11 | `pi-mcp-adapter` can expose MCP tools as direct tools under their own names (`directTools: true`, `toolPrefix: "none"`), and this repo already uses that for conversation agents. The runner already ends a `pi` turn after the terminal tool (`_abort_after_terminal_submit`), so the extension's own abort is not needed for that. | `factory/agents/agent_runner.py::build_mcp_json`, `factory/agents/backends/pi.py` |
| F12 | The `pi` backend needs `OPENAI_API_KEY` and writes an `openai-completions` model file. The CLI backend reads a different set of base-URL and key variables. One provider row today carries one engine's variables. | `pi.py::_write_pi_config`, `_claude_env.py` |
| F13 | Any attempt whose process did not succeed is retried up to 5 times with backoff (10, 20, 40, 80 s) and logged as "provider may be unreachable". The CLI stream classifier knows only `auth_error`, `rate_limit` and `provider_error`. | `factory/role_runner.py::_classify_attempt`, `_claude_stream.py::classify_claude_error` |
| F14 | A per-run sandbox mode is applied by mutating `os.environ["FACTORY_SANDBOX_MODE"]` and restoring it at cleanup. | `factory/pipeline_setup.py::_provision_sandbox` |
| F15 | The Submit Run dialog hard-codes "Docker runs pi agents only. CLI-based agents need Local or Codespaces." | `frontend/.../goalSubmit/HowSection.tsx` |
| F16 | Vendor names already exist in code, against the standing rule: `claude_code.py`, `_claude_env.py`, `_claude_stream.py`, `should_use_claude_code`, `_CLAUDE_IDS`, `seed_providers.py`, the refusal text in `provider_binding.py`. | as listed |
| F17 | Size limits are already exceeded in files this work touches: `pi.py` 1815 lines, `docker.py` 795, `role_runner.py` 666 (limits 200 to 250). | `factory/AGENTS.md` R001, `factory/agents/AGENTS.md` R008 |
| F18 | The built-in recipe nodes (`factory/nodes/coder.py`, `test_writer.py`, `reviewer.py`, `score_pull_request_risk.py`) call `run_role_with_schema`, which applies the advisory `chmod` but **not** the snapshot-and-undo. The user confirmed the first three are not in use; they are removed (S15). | `factory/role_runner.py`, `factory/nodes/` |
| F19 | Two things still hang off the recipe path. `score_pull_request_risk.py` is a starter-kit action (`kit.json` requires it) and calls `run_role_with_schema` for the `pull_request_risk_scorer` role. `post_review_verdict.py` imports `post_review` and `run_git_in` from `factory/nodes/reviewer.py`. | `factory/nodes/`, `starter-kit/kit.json` |

### 2.1 Is `execution_environment.readonly` enforced under the CLI engine?

**Yes, for registry agent nodes, and it is the same enforcement as under `pi`.**

How it works: `generic_agent_runner._run_prepared_agent` wraps the whole attempt loop in
`locked_paths_kept(...)` before any engine is dispatched. That takes a git tree snapshot of the
workspace, lets the engine run, then diffs the locked folders and puts back whatever changed
(`git restore --source=<snapshot>` for edits and deletions, `rm` for additions), and appends a note
to the report. It does not know which engine ran.

How it was verified: a throwaway test (kept outside the repo, deleted afterward) ran
`run_generic_agent` with a pinned provider that selects the CLI engine, a `readonly: ["tests/"]`
agent, and a stubbed `run_claude_code_direct` that unlocked and rewrote `tests/a.py` and edited
`main.py`. Result: the CLI path was the one dispatched, `tests/a.py` was restored, `main.py` kept
its edit, and the report carried the "undid this agent's changes" note. The first run of the probe
also showed the advisory `chmod` fires before a CLI dispatch (the stub hit `PermissionError` until
it unlocked the file).

What is **not** equal or not covered today:

- No test in the repo pins this for the CLI engine. `test_locked_paths.py` patches `run_pi_direct` only.
- Whole-workspace read-only (`"."`) uses different preventive mechanisms: `pi` gets a `--tools`
  list without writers; the CLI engine gets `--disallowedTools`. Equivalent in intent, unproven in effect.
- `_pi_flag_cfg` drops `readonly` for the CLI engine. That only affects the preventive flag, since
  dispatch passes `role_readonly` separately, but it reads like a hole and should go.
- MCP tools that can write are not removed by read-only mode on either engine.
- Not verified live in a real Codespace (the lock runs `git` through `exec_in_sandbox` at
  `/workspace/repo`; the emulator run did not exercise it).
- The recipe-node path has no undo at all (F18). The three unused nodes are removed (S15). The
  risk scorer stays on that path (F19); it reads a diff and writes nothing, so the gap has no
  effect there, but see section 10.

---

## 3. Decisions

Each decision names the Violation that shaped it. If the name were removed, a different (worse)
option listed under "Rejected" would be the natural choice.

### D1. The engine is chosen per run; the precedence has three levels and no code default

Precedence, highest first:

1. **Run request**: `engine`. One engine for the whole run.
2. **Project default**: `default_engine` on the project.
3. **Platform default for the run's sandbox mode**: settings keys `engine.default.docker`,
   `engine.default.local`, `engine.default.codespaces`.

If none yields a value, the submission is rejected with `engine_not_chosen`. There is no fourth,
hard-coded level.

Level 3 is seeded as `docker: pi`, `local: cli`, `codespaces: cli` (user decision). One consequence
to expect: a local run with no engine named now lands on `cli`, so it needs the CLI engine on the
worker host and a `cli` block on every provider its agents use (D3). Where either is missing the
run is refused with the cause; it does not drop to `pi`.

The sandbox mode is resolved in the same step and by the same rule (request, then
`sandbox.default_mode`), because level 3 depends on it. Both resolved values are written into the
run's loop params, so the task row, the pin and the worker cannot disagree.

Resolution happens **once, in the orchestrator** (`RunPlacementResolver`), and is called from both
places that cut a pin: `SubmitRun` and `TaskRunStarter`. The second call matters for tasks stored
before this change: on requeue they have no `engine` in `LoopParamsJson`, so the resolver fills it
then.

- **Violation that decides it: Distributed Monolith.** The engine must not live in any published,
  immutable artifact, or changing it again requires republishing. That rules out the loop-level and
  node-level override *inside a Loop definition*.
- **Second Violation: Silent Fallback.** A default buried in code ("`pi` unless told otherwise") or
  inferred from the sandbox mode in the worker would be a default nobody chose and no record shows.
  Making level 3 explicit settings data means the default is visible, editable and, once resolved,
  stored.
- **Third: Paper Tiger.** A default that exists only as a Studio prefill (F4) meets the spec for
  dialog users and fails for the issue-run endpoint, triggers and scripts. Resolution is therefore
  server-side.

Rejected:

| Alternative | Why not |
|---|---|
| Override on the loop or on a loop node | Freezes the engine into a published version again. This is the defect being removed. |
| Sandbox mode implies the engine, in worker code | A hidden default, and it couples two independent choices. Docker will be able to run both engines (D7). |
| Keep `FACTORY_AGENT_BACKEND` as the switch | Ambient, run-wide, unrecorded (F1). Two runs of the same pin could differ. |
| Engine as a field on `model_binding` | Immutable once published, so it reproduces today's cost exactly. |
| A separate "engine binding" registry kind | A new versioned artifact for a single string. More surface, same information as a run param. |

**One engine per run in v1.** A per-agent run parameter for mixed-engine runs was proposed and cut
by the user, from the API as well as the Studio. The pin still stamps the engine on each agent node
(D2), so adding a per-agent choice later changes what the resolver accepts and nothing in the pin
or the worker.

### D2. The pin records the engine on every agent node

At pin cut, a new step (`snapshot_closure_engines`, next to `snapshot_closure_providers`) reads
`bound_params.engine` and writes it on each agent node, nested loops included:

```json
"config": { "...": "...", "resolved_engine": { "name": "cli" } }
```

The worker reads **only** `resolved_engine` to pick the engine. Because the stamp is in the closure
and the params are in `bound_params`, the content hash covers the choice (F2). Same loop, same
params, same engine gives the same pin; a different engine gives a different pin.

Where the choice came from (`run`, `project`, `platform_default`) is not part of the pin. It is
returned in the submit response and logged by the orchestrator. Putting it in the pin would make
two pins for identical run content.

- **Violation that decides it: Distributed Monolith** (the same one `provider_binding.py` already
  names for providers). A run-wide engine value read at dispatch time is shared mutable state
  across nodes. Stamping per node means each node carries everything it runs on, and adding
  per-node choice later changes the resolver's input only, not the pin or the worker.
- **Black Box** is why the stamp is explicit rather than derived: "which engine did this pin mean?"
  must be answerable by reading the pin, not by re-running a predicate over provider fields.

Pin cut accepts a missing `engine` (the Studio's `dry_run` preview and other read-only uses do not
have one). A pin with no stamp cannot run: see the migration bridge in section 6.

### D3. A provider record declares which engines it serves; the model binding is unchanged

`providers` gains an `engines` JSONB column:

```json
{
  "pi":  { "env_vars": { "...": "..." }, "provider_family": "openai" },
  "cli": { "env_vars": { "...": "..." }, "bin": "<binary name>" }
}
```

- Top-level `env_vars` stay as the variables common to every engine. An engine block's `env_vars`
  are layered on top for that engine only.
- An engine absent from the map means the provider does not serve it. Pin cut refuses the run:
  `provider 'X' does not serve engine 'cli' (agent 'coder')`.
- `agent_provider` stays as a legacy column, read only to backfill `engines.pi.provider_family`.
- `engines.cli.bin` is the name of the CLI engine's binary. The user ruled that Dockerfiles and
  toolchain manifests are **not** data for the no-vendor-names rule, so that name cannot live in
  them or in code. The provider row is registry data, it is snapshotted into the pin, and the
  worker reads the binary name from there. The `"claude"` default in
  `claude_code.py::_execute_claude_code` is removed; a `cli` block without `bin` is refused at
  upsert.

`model_binding` stays `{provider_id, model}` and stays immutable. It now means *which model, served
by whom*. How the model is driven is the engine. The 409 in `agent_definitions.py` remains correct
and stops costing anything.

For the local llama.cpp server, which speaks both wire protocols, the operator adds a `cli` block
to the existing `local-llama` row. That is one registry edit, after which every agent bound to
`local-llama` can run on either engine.

- **Violation that decides it: Distributed Monolith.** Today "serve the other engine" is a second
  provider row, and switching rows is what forces new agent versions.
- **Leaky Narrative** rules out the tempting alternative of a `wire_protocols: [...]` list with a
  code table from protocol to engine: callers would have to know protocol names, and those names
  are vendor names, which the standing rule keeps out of code. With per-engine blocks the code
  never names a protocol; the variable names are registry data.

Rejected: one provider row per engine (today's state); deriving engine support from which variable
names appear in `env_vars` (guessing, and it puts vendor variable names into a predicate).

Not added: a per-engine model alias map. It would only be justified if the open
`unrecognized_model` diagnosis shows the CLI engine needs a different model name than `pi` for the
same model. Until then it is speculation.

### D4. One engine-neutral agent contract; the worker normalizes old and new shapes

The contract an agent definition carries, all of it already valid on the wire except `schema`
being required and `engines` being new:

```json
{
  "skills": { "names": [], "tools": ["read", "grep", "find", "ls", "bash", "edit", "write"] },
  "output_contract": {
    "submit_tool": "submit_coder_report",
    "output_file": ".pi-output/coder.json",
    "description": "Submit the final implementation result.",
    "schema": { "type": "object", "required": ["status", "summary", "files_changed"], "properties": { "...": {} } }
  },
  "execution_environment": { "readonly": ["tests/"], "unix_user": "agent-coder", "max_retries": 2, "engines": ["pi", "cli"] }
}
```

- `skills.tools` holds **capability names** from `tool_policy.NEUTRAL_TOOLS`, plus `mcp:server/tool`.
  `tool_policy.py` stays the single per-engine mapping and keeps raising on a name an engine cannot
  express.
- `output_contract.schema` is the one schema for both engines. `description` becomes the submit
  tool's description on both.
- `execution_environment.engines` is an optional **constraint**: the engines this agent supports.
  Absent means any. Example: an agent whose attached plugin uses parts `pi` cannot load.
- `skills.pi_extension` and `skills.pi_tools` are legacy. They remain accepted, because the kit's
  existing versions are not republished (section 6); new authoring uses the neutral keys.
- `output_file` keeps its `.pi-output/` path. The name is historical; the contract is unchanged.

In the worker, one pure function, `neutral_agent_contract(node_config) -> Result[AgentContract]`,
turns either shape into the same frozen dataclass. Everything downstream (tool flags, submit
staging, read-only setup) takes `AgentContract` and an engine name. It runs with no network and no
sandbox.

- **Violation that decides it: Leaky Narrative.** `pi_extension: factory/extensions/src/coder.ts`
  is an implementation path in a business definition; an author had to read the worker's source to
  write it.
- **Infected Core** is why normalization is a pure function over the node config instead of logic
  spread through `generic_agent_setup.py` behind `should_use_claude_code` checks (five call sites
  today): the contract must be testable with no engine installed.

### D5. One submit path: the MCP submit server, for both engines

`factory/mcp_servers/role_submit_mcp.py` becomes the only implementation of "validate the report
and write the output file". The CLI engine already uses it. `pi` gets it through `pi-mcp-adapter`
as a direct tool under the tool's own name (F11). Per-agent `pi` extensions stop registering submit
tools and are then deleted.

Changes to the server so that both engines get what `pi` has today:

- Reject a second submit with a clear error instead of overwriting (F7).
- Validate the JSON Schema subset the shipped schemas use: `type`, `required`, `enum`,
  `maxLength`, `items`, nullable unions. A schema using a keyword outside the subset is refused
  before any sandbox exists, with the keyword named. The server stays stdlib-only so it can be
  copied into any sandbox.
- Take the tool description from `output_contract.description`.

- **Violation that decides it: Distributed Monolith**, with F9 as the evidence. Two hand-kept
  implementations of one policy already rotted in this codebase: `bounded_bash.ts` swears equality
  with a Python file that no longer exists. Keeping a TypeScript submit tool and a Python one "in
  sync" would repeat that. F6 and F7 show the drift has already happened for submit.
- **Fossil Comments**: the header of `bounded_bash.ts` and the `dotnet build` guidance inside
  `coder.ts` (a stack-neutral agent) are deleted as part of this, not carried over.

Rejected: one generic TypeScript extension for `pi` plus the Python server for the CLI engine (two
implementations, kept equal by hope); keeping per-agent extensions and generating the CLI schema
from TypeBox (a build step that makes TypeScript the source of truth for a Python-validated contract).

**Risk carried by this decision, and its gate.** It puts the adapter on the critical path of every
`pi` run. Slice S0 includes a spike with a pass/fail result: in the sandbox image, with a cold
adapter cache, `pi` must list and successfully call `submit_coder_report` by that exact name through
the staged server, inside a `--tools` allow-list. If the spike fails, the contingency keeps the
decision's point (one implementation): a ~30-line generic `pi` extension registers the tool and
pipes the arguments to the **same** Python module run one-shot (`--validate-and-write`). The frozen
submit contract (section 4.4) is identical either way, so no other slice is affected.

Behavior change to measure: the extensions also inject prompt guidelines into `pi`'s system prompt.
Those go away. The standing rule says constraints are enforced in code, not prose, so this is the
intended direction, but it changes what a local model sees. The user accepted the loss, gated by a before/after
requeue of the same task, which is an acceptance item of S6.

### D6. One bash-bounds policy, applied by each engine's own mechanism

A single module, `factory/engines/bash_bounds.py`, owns the three numbers (default timeout 180 s,
ceiling 600 s, output cap 4000 characters) and the reasons for them, moved from the TypeScript
comments. It exposes them as environment values. Each engine applies them natively:

- `pi`: one generic extension (`factory/extensions/src/engine_tools.ts`) registers the existing
  bounded `bash` for every `pi` agent that has the `bash` capability. `bounded_bash.ts` reads the
  bounds from the environment instead of holding its own constants.
- CLI engine: its launch adds a settings fragment that sets the engine's own bash default-timeout,
  max-timeout and max-output settings to the same values. The local binary (2.1.348) lists
  `--settings <file-or-json>`; the three setting names must be recorded, with the version they were read from,
  from the documentation of the CLI engine installed where the conformance suite runs, the way
  `artifact_materializer.py` records the flags it relies on. They are stated here from general knowledge of that engine, not from this repo.

- **Violation that decides it: Computational Friction** is what the bound prevents (defect #41: a
  hung command burns the whole attempt), so "both engines bounded" is a requirement, and F8 shows
  the CLI engine is not bounded by the platform today.
- **Leaky Narrative** rules out the single-implementation alternative of serving `bash` as an MCP
  tool to both engines: the model would see a renamed tool (`mcp__...`) in place of the native one
  each engine and its model are tuned for, and the CLI engine's own handling of that tool would be
  bypassed. Policy is shared; mechanism stays native. The conformance test (D9) is what keeps the
  two mechanisms honest, by measuring behavior instead of comparing constants.

### D7. Sandboxes declare the engines they can run, through a toolchain manifest

A sandbox says what it can run with an **engine toolchain manifest**:

```json
{ "schema": 1,
  "analysis_python": "/usr/local/bin/python3",
  "engines": {
    "pi": { "version": "0.57.1", "home": "/home/agent",
            "mcp_adapter": "/opt/pi-extensions/lib/node_modules/pi-mcp-adapter/index.ts",
            "artifact_root": "/home/agent/.factory-artifacts" } } }
```

The keys under `engines` are the neutral engine ids and nothing else names an engine. A manifest
never carries a vendor's binary or package name (user decision); a later `cli` entry would hold
`home` and `artifact_root` only, with the binary name still coming from the provider block (D3).

Each sandbox driver gains one function on the shared port (keeping `FACTORY-ROOT-R006`: same public
surface on every driver): `engine_support(image, binaries) -> Result[EngineSupport]`, where
`binaries` is the engine-to-binary-name map taken from the pin's provider snapshots.

| Mode | Where the manifest comes from | When it is read |
|---|---|---|
| docker | The image label `factory.engines`, written by the Dockerfile from the same file that is copied to `/etc/factory/engines.json`. It declares `pi` only. | `docker image inspect`, before any container. |
| local | Built by probing the worker host: `pi`, and the `cli` binary named by the pin. | Before the workspace is cloned. |
| codespaces | The driver's declared set: `cli` only, supplied by the target repo's devcontainer. Verified after creation by a version probe that tears the Codespace down on failure. | Declaration before creation; probe after. |

`require_run_supported(closure, support)` runs in `pipeline_setup._provision_sandbox` where
`require_engines_supported` runs today: before any env change, before any sandbox. It refuses with
`NonRetryableCycleError` and names the cause, for example:

- `sandbox image ghcr.io/.../sandbox-python:TAG declares engines [pi]; agent 'coder' is pinned to 'cli'`
- `sandbox image X declares no engines (label factory.engines missing); rebuild it from the current Dockerfile`
- `codespaces sandboxes run engines [cli]; agent 'coder' is pinned to 'pi'`
- `engine 'cli' binary '<name>' was not found on the worker host (agent 'coder')`

The same pre-sandbox step also runs the pure contract checks for every agent node: every tool maps
on the pinned engine, the schema uses only supported keywords, a submit tool has a schema. All of
these are known from the pin, so none should cost a sandbox.

The three hard-coded image paths go away because the worker takes them from the manifest:
`pi.py::CONTAINER_AGENT_HOME`, `generic_agent_setup.py::_DEFAULT_MCP_ADAPTER_PATH`, and the
`artifact_materializer.py` root.

**Docker runs `pi` only for now** (user decision). The images are not given the CLI engine in this
work. What the manifest buys today is that this stops being a rule written in worker code
(`if sandbox_mode == "docker"`) and becomes a declaration the image makes about itself, so adding
the CLI engine later is an image change and a new manifest entry, with no worker edit. The cost of
deferring is worth stating plainly: Docker is the only mode that enforces an egress allow-list, so
until then every CLI-engine run executes where egress is unrestricted (the worker host or a
Codespace).

- **Violation that decides it: Silent Fallback.** An unlabeled image is not assumed to be a `pi`
  image; it is refused. The check takes a declaration and compares it; it has no branch that
  substitutes an engine.
- **Black Box** is why a declaration alone is not trusted for Codespaces: the devcontainer belongs
  to the customer's repo, so a post-create probe reports "the declared engine is not actually
  there" as itself, instead of as a later, unexplained agent failure.
- **Forensic Coding** is why paths move into a manifest: a reader of `/home/agent/npm/lib/...` in
  `generic_agent_setup.py` has to find the Dockerfile to learn why that string is right.

Rejected: a mode-to-engines table in the orchestrator or the Studio (a second copy of what the
image knows; F15 is such a copy and will be false the day images carry both engines); installing an
engine into a running sandbox on demand (slow, needs egress the allow-list forbids, and makes "what
ran" depend on a download).

Resulting support in v1: docker runs `pi`; codespaces runs `cli`; local runs both.

Not in this work (user decisions): the CLI engine in Docker images, and `pi` in Codespaces. Also
deferred: the worker reporting its support matrix to the orchestrator so the Studio can disable
impossible pairs before submit. In v1 an impossible pair fails at setup, in seconds, having created
nothing.

### D8. Read-only enforcement stays the engine-neutral undo; nothing engine-specific is added

`locked_paths_kept` is the enforcement on both engines (verified, section 2.1). The design keeps it
as the only authority and equalizes the preventive hints: `chmod` in container modes for both,
writer tools removed for whole-workspace read-only on both.

- **Violation that decides it: Distributed Monolith**, again in the small. The CLI engine could
  take per-path deny rules in its settings. Adding them would give one engine a second enforcement
  the other lacks, and the two would drift. One authority, measured by the conformance test.
- **Sensor**: the undo note in the report already makes the event visible. The conformance test
  asserts it appears on both engines.

Flagged, not inherited silently: write-capable MCP tools escape read-only mode on both engines.
The recipe nodes that lacked the undo are removed (S15).

### D9. A conformance suite proves the engines agree

Two tiers, both parametrized over every registered engine, both using the **same** agent
definition and task.

**Tier 1, launch conformance (unit, no binaries, no network).** For one `AgentContract`, build each
engine's launch plan and normalize it back to capabilities. Assert, for every engine: the same
capability set is offered; the submit tool has the same name, description and schema; the same bash
bounds are present; whole-workspace read-only removes every writer; an unmappable tool raises.

**Tier 2, behavior conformance (integration, real engine binaries, scripted model).** A scripted
model server (test double, speaks both wire protocols, replays a fixed list of tool calls and
records the tool list each engine sent it) drives each engine through the same script in the same
seeded git repository:

| Step the script makes the model take | Must be equal across engines |
|---|---|
| The engine's first request | Tool list, normalized to capability names |
| `bash`: sleep longer than a 1 s test bound | Command is killed at the bound; no orphan process; the result says it timed out |
| `bash`: print 50,000 characters | Output is capped with a marker |
| edit `main.py` | File changed |
| write `tests/new.py` (locked) | File gone afterward; the report carries the undo note |
| a tool outside the agent's list | Not offered, or rejected; never executed |
| submit with a required field missing | Validation error returned to the model; no output file |
| submit valid | Output file content identical byte for byte after key sorting |
| submit again | Rejected; first report kept |
| model server answers 400 "unknown model" | One attempt, permanent failure, the engine's error code in the message |
| model server answers 503 twice, then succeeds | Retried; succeeds |

The suite compares a normalized **observation record** per engine and fails on any difference,
printing the differing field. Rules that keep it from being a Paper Tiger:

- A missing engine binary is a failure, not a skip, unless `FACTORY_CONFORMANCE_ENGINES` names a
  narrower set explicitly.
- The suite includes planted divergences (run one engine with the bash bounds removed; run one with
  the second-submit guard off) and asserts the comparator reports each. A comparator that has never
  been seen to fail is not trusted.
- Tier 2 runs in **local** mode, the only mode that runs both engines in v1, on a machine that has
  both binaries: the worker host today. The CLI binary's name reaches the suite through its
  provider fixture's `engines.cli.bin`, read from an environment variable so the repo names no
  vendor. How CI gets that binary is not settled (section 10). Until it is, CI runs Tier 1 on every
  change, and Tier 2 is a required run on the worker host before S6 and S14 merge.

### D10. Engine failures are classified, so a permanent error is not retried as an outage

Each engine adapter returns a `failure_kind` with its result: `transient` (connection refused,
5xx, rate limit, timeout) or `permanent` (unknown model, authentication, invalid configuration).
`role_runner` retries only `transient`. `permanent` raises `AgentExecutionError` on the first
attempt, carrying the engine's own code.

- **Violation that decides it: Black Box.** "provider may be unreachable" printed for
  `unrecognized_model` is a sensor reporting the wrong thing; it sends the reader to the network.
- **Computational Friction**: five attempts with 150 s of backoff for an error that cannot change.

This is in scope because the conformance suite needs one failure vocabulary across engines anyway.

---

## 4. Data model, API and contract changes

These shapes are **frozen by slice S0**. Slices build against them and do not renegotiate them.

### 4.1 Reserved run params (orchestrator to pin)

| Key in loop params / `bound_params` | Type | Notes |
|---|---|---|
| `sandbox_mode` | `"docker" \| "local" \| "codespaces"` | Exists. Now always present after resolution. |
| `engine` | `"pi" \| "cli"` | New. Always present after resolution. One value for the whole run. |

A loop that declares a slot with one of these names is refused at publish.

### 4.2 Pin closure (context-service to worker)

On every agent node: `config.resolved_engine = {"name": "<engine>"}`.
`config.resolved_provider` gains `engines` (the column from 4.3), snapshotted in the same
transaction as today.

Pin-cut refusals (HTTP 422, each with a stable `code`):

| `code` | Message shape |
|---|---|
| `engine_unknown` | `engine 'x' is not one of [pi, cli]` |
| `engine_not_supported_by_agent` | `agent 'coder' supports engines [pi]; this run chose 'cli'` |
| `provider_does_not_serve_engine` | `provider 'local-llama' does not serve engine 'cli' (agent 'coder')` |
| `agent_contract_not_neutral` | `agent 'x@3' has a pi-only extension and no output_contract.schema; it cannot run on 'cli'` |

### 4.3 Provider record (context-service)

- Migration `058_provider_engines.sql`: `ALTER TABLE providers ADD COLUMN engines JSONB NOT NULL DEFAULT '{}'`, then backfill:
  rows whose `agent_provider` is one of the two CLI spellings get `{"cli": {"env_vars": {}, "bin": "<the binary name>"}}`;
  every other row gets `{"pi": {"env_vars": {}, "provider_family": <agent_provider>}}`. Vendor literals appear in this migration only.
- `Provider`, `UpsertProviderRequest`, the mapper, the repository upsert and `_provider_record` carry `engines`.
- The built-in CLI provider row moves out of `seed_providers.py` (Python that names a vendor, F16)
  into the migration, which is where vendor identity is allowed.
- Upsert validation: every key of `engines` is a known engine id; each block is an object; a `cli`
  block has a non-empty `bin`.

### 4.4 Submit contract (worker, both engines)

Inputs staged for the submit server, by environment: `FACTORY_SUBMIT_TOOL_NAME`,
`FACTORY_SUBMIT_SCHEMA_JSON`, `FACTORY_SUBMIT_DESCRIPTION`, `FACTORY_OUTPUT_FILE`.
Behavior: the tool appears to the model under exactly `FACTORY_SUBMIT_TOOL_NAME`; arguments are
validated against the schema subset; a valid call writes the file atomically and returns success; an
invalid call returns an error naming the field and writes nothing; a second valid call is rejected
and the first report is kept.

### 4.5 Worker interfaces (signatures frozen in `factory/engines/`)

```python
EngineName = Literal["pi", "cli"]

def engine_for_node(node_config: dict) -> Result[EngineName]: ...          # S5
def engine_env(node_config: dict, engine: EngineName) -> Result[dict[str, str]]: ...  # S5
def neutral_agent_contract(node_config: dict) -> Result[AgentContract]: ... # S6
def launch_plan(contract: AgentContract, engine: EngineName, toolchain: EngineToolchain) -> Result[LaunchPlan]: ...  # S6
def submit_server_config(contract: AgentContract, toolchain: EngineToolchain) -> dict: ...  # S7
def bash_bounds_env() -> dict[str, str]: ...                                # S8
def classify_failure(engine: EngineName, status: str, provider_errors: list[str], stderr: str) -> FailureKind: ...  # S9
def engine_support(image: str | None, binaries: dict[EngineName, str]) -> Result[EngineSupport]: ...  # S10, one per driver
def require_run_supported(closure: dict, support: EngineSupport) -> None: ...  # S10
```

`AgentContract`, `LaunchPlan`, `EngineToolchain`, `EngineSupport` and `FailureKind` are frozen
dataclasses or enums with no behavior. Engines are looked up in one table
(`ENGINES: dict[EngineName, EngineAdapter]`); adding an engine is a new adapter, a new manifest
entry and a new column in `tool_policy`, and no edit to dispatch.

### 4.6 Orchestrator API

| Endpoint | Change |
|---|---|
| `POST /api/runs` | Request gains `engine`. Response gains `placement: {sandbox_mode, engine, engine_source}`. |
| `POST /api/github/{owner}/{repo}/issues/{n}/run` | `RunIssueRequest` gains `sandbox_mode` and `engine`; `BuildRunRequest` forwards them. |
| `POST /api/projects/{id}/jira-issues/{key}/run` | Gains `engine` (it already has `sandbox_mode`). |
| `GET`/`PUT /api/settings/platform` | Gains `defaultEngines: {docker, local, codespaces}` (seeded `pi`, `cli`, `cli`) and `engines: [{id, label}]`. |
| Project config (`PUT /api/projects/{id}/config`) | Gains `defaultEngine` (nullable). |

Submission failures use the existing `SubmitRunFailure` result with new kinds `EngineNotChosen` and
`PlacementInvalid` (unknown engine or mode), mapped to 422. Pin-cut 422s pass through with their
`code`.

### 4.7 Studio

- `HowSection` gains an **Engine** `ChoiceSelect` beside Sandbox Mode. Options and labels come from
  platform settings; nothing about engines is a literal in `frontend/src/`.
- Default selection: project default, else the platform default for the selected sandbox mode.
  Changing the sandbox mode re-applies the default unless the user has picked an engine by hand.
- The hard-coded hint (F15) is deleted. A refusal from submit is shown verbatim, as today.
- The issue-run actions send `sandbox_mode` and `engine`.
- Settings gains the three default-engine selectors; the project form gains a default engine.
- `noNativeSelect.test.ts` continues to guard the dialog.

---

## 5. What changes for an author and for an operator

- **Author**: writes `skills.tools`, `output_contract.schema`, optional `execution_environment.engines`. Never names an engine's file or flag.
- **Operator**: adds an engine block to a provider once. Picks an engine per run, or sets a project or platform default.
- **Reader of a run**: the pin shows `resolved_engine` per agent; step evidence already records `engine_launch`.

---

## 6. Migration

Published versions are immutable, so migration is by reading old shapes, not rewriting them.

1. **Existing pins and tasks.** A pin with no `resolved_engine` is from before this change. During
   the bridge (slices S5 through S12), the worker derives the engine the old way and logs
   `engine_source=legacy_provider` at WARNING. Slice S14 removes the bridge; after it, such a pin is
   refused with "This run's pin predates engine stamping; requeue the task to cut a fresh pin."
   (`selection.PIN_PREDATES_ENGINE_STAMPING`), the same wording pattern as provider pinning. Requeue works because `TaskRunStarter` resolves placement for tasks that lack it (D1).
2. **Existing agent versions are not republished** (user decision). `coder@4`, `test_writer@4`,
   `pull_request_reviewer@1` and `ticket_triager@1` keep their numbers and their content, and the
   starter-kit loops keep pointing at them. `neutral_agent_contract` maps the four shipped
   extension paths to schemas stored as data in `factory/engines/legacy_schemas/`, generated once
   from the TypeBox definitions and then frozen, so these versions run on **either** engine as they
   are. The `pi_extension` string in those definitions stops being a file to load and becomes a key
   into that table; the TypeScript files behind it are deleted in S14.
   This makes the table **long-lived, not a bridge**: it stays for as long as the kit ships those
   versions. It is retired the next time the kit's agents are republished for a reason of their
   own, at which point they take the neutral shape (D4).
3. **A custom `pi_extension`** (not one of the four) keeps loading on `pi` exactly as today and is
   refused on `cli` with `agent_contract_not_neutral`.
4. **Publish rules.** Because the kit's existing versions must still publish into a fresh
   registry, context-service does **not** reject `skills.pi_extension` or `skills.pi_tools`. The
   rule it enforces in `_reject_bad_wire_shape` is narrower: an agent with a `submit_tool` must
   carry either `output_contract.schema` or a `pi_extension`. New authoring guidance and the
   Studio's agent form use the neutral shape only.
5. **The CLI-bound test copies** (`coder@5`, `test_writer@5`, `pull_request_reviewer@2`,
   `build_feature_claude_code@1`) are left alone. They are registry rows, not files; deactivating
   them is an optional registry step at cleanup. Their pins still resolve.
6. **Providers.** Migration 058 backfills `engines`. The operator then adds the `cli` block (with
   `bin`) to `local-llama`. No agent changes.
7. **Images.** The sandbox images are rebuilt with the label and the manifest file, declaring `pi`.
   Nothing else in them changes. An image without the label is refused (D7), so the rebuild lands
   before S10 is switched on.
8. **Environment switches.** `FACTORY_AGENT_BACKEND` and the `ambient_sso` inference stop selecting
   the engine for pinned agent nodes. Conversation agents (`agents/agent_runner.py`) are not pinned
   agent nodes and are out of scope.
9. **Recipe nodes.** `factory/nodes/coder.py`, `test_writer.py` and `reviewer.py` are removed, with
   their role and recipe files (S15). `score_pull_request_risk` stays on `run_role_with_schema`
   (F19) and keeps the old environment-based engine selection through one named function, until
   the question in section 10 is answered.

---

## 7. Risks

| # | Risk | Mitigation |
|---|---|---|
| R1 | `pi` cannot reliably call the submit tool through the adapter (cold cache, offline mode, allow-list). | S0 spike with a pass/fail gate; contingency in D5 keeps one implementation. |
| R2 | Dropping the extensions' prompt guidelines changes local-model behavior. Accepted by the user. | Before/after requeue of the same task in S6's acceptance; guidelines that are real constraints become schema or tool checks. |
| R3 | The CLI engine's bash settings differ in meaning from the `pi` extension (kill of the process group, where output is cut). | Tier 2 measures behavior. A difference becomes a decision recorded in the suite, not a surprise. |
| R4 | With Docker limited to `pi`, every CLI-engine run executes without an enforced egress allow-list (worker host or Codespace). | Known and accepted for now. The manifest makes adding the CLI engine to an image a declaration, not a worker change. |
| R5 | Unlabeled or customer-built sandbox images are refused after S10. | Rebuild first; the error names the image and the missing label. |
| R6 | The neutral-to-CLI tool table may name tools the pinned CLI version no longer has (for example the `ls` mapping). An unknown name in an allow-list may be ignored without error. | Tier 2 compares the tool list the engine actually sent. |
| R7 | Files over their size limit (F17) attract more code. | New logic goes in new modules under `factory/engines/`; slices that touch `pi.py` or `role_runner.py` must leave them shorter. |
| R8 | `os.environ` mutation for the sandbox mode (F14) is unsafe if a worker ever runs two cycles at once. | Not fixed here. The engine is deliberately never placed in process env; it travels in node config. Flagged for a separate fix. |
| R9 | Two services each validate part of the run (pin cut: provider and agent constraints; worker: tools, schema subset, sandbox). | The split follows who owns the data; no rule is checked in two places. The table in 4.2 and the list in D7 are the whole set. |
| R10 | The egress allow-list must include the host of the engine-specific base URL. | `closure_egress_hosts` reads the engine block's `env_vars` too (S5), with a test. |
| R11 | The legacy-schema table is now long-lived, and it is keyed by a path string to files that no longer exist after S14. A reader will not know why. | The table module states the reason and the retirement condition; a test asserts each table schema equals the TypeBox schema it was generated from, captured before the files are deleted. |
| R14 | The `local` default is now `cli`. A local run whose providers have no `cli` block is refused where it used to run on `pi`. | The refusal names the provider and the engine. Add the `cli` block to `local-llama` in the same rollout as S3. |
| R15 | Tier 2 conformance cannot run in the sandbox image (it has one engine), and CI has no approved way to obtain the CLI binary. | Tier 2 is a required worker-host run before S6 and S14 merge; section 10. |
| R16 | `score_pull_request_risk` keeps one caller on the recipe path with environment-chosen engine. | Isolated in one named function inside `factory/engines/selection.py`; section 10. |
| R12 | Codespaces behavior (read-only undo, staged submit server) is verified only against the emulator. | One live Codespace run is an acceptance item of S10. |
| R13 | The uncommitted working-tree changes overlap S5 and S10. | They are committed before S0 (section 9). |

---

## 8. Work breakdown

One implementer per slice, each in its own git worktree. Skill set in brackets. File ownership is
exclusive: a file appears under one slice only. Per the standing rule, an implementer runs only its
targeted test files; the full suite is run by whoever merges.

### 8.1 Order

```
P0  commit working tree (user)
S0  contracts + spike                      serial, first
--- wave 1: all parallel after S0 ---------------------------------------------
S1  provider engines + pin stamp           [context-service]
S2  publish rules                          [context-service]   small
S3  placement resolver + APIs              [orchestrator]
S4  Studio engine choice                   [frontend]
S5  engine from the pin                    [worker]
S7  one submit path                        [worker + TypeScript]
S8  bash bounds                            [worker + TypeScript]
S9  failure classification                 [worker]
S10 sandbox engine support + manifest      [worker + Docker]
S12 conformance suite (authoring)          [worker/test]
S15 remove unused recipe nodes             [worker]
S6  neutral contract + launch plans        [worker]   develops in wave 1 against S0 stubs
--- merge order ---------------------------------------------------------------
S1, S2, S3, S15 -> S5, S7, S8, S9, S10 -> S6 -> S4 -> S12 green -> S14
```

Removed after the user's answers: **S11** (neutral starter kit: nothing is republished) and
**S13** (`pi` in Codespaces: not wanted now). The numbers are not reused. **S15** is new.

Truly parallel: every wave-1 slice, because each builds against the S0 contracts and owns its own
files. What must wait: S6 **merges** after S5, S7, S8 and S10 because it replaces their stubs with
real calls. S12 is authored in parallel and goes green only after S6. S14 waits for everything.
S15 touches no file another slice owns and can merge as soon as it is ready; it is listed early so
S5 and S9 see the smaller call graph. Deployment order: context-service (S1, S2) and orchestrator
(S3) before the worker slices, since the worker bridge tolerates old pins but the new path needs
stamped ones. The `cli` block on `local-llama` goes in with S3, because S3 turns on the
`local: cli` default (R14).

### 8.2 Slices

**S0. Contracts and spike** [worker]
- Owns: `factory/engines/__init__.py`, `factory/engines/types.py`, `factory/engines/interfaces.py`
  (the signatures in 4.5, bodies raising `NotImplementedError`), `factory/tests/fixtures/engine_contract/`
  (one stamped pin node, one provider record with both engine blocks, one toolchain manifest, the
  four shipped legacy agent definitions, one neutral agent definition).
- Spike (throwaway branch, result written into this document): the D5 gate. **Status: deferred to round 2.** The contracts above shipped without it; the D5 contingency keeps the submit contract (4.4) identical either way.
- Accept: fixtures validate against the dataclasses; importing `factory.engines` pulls in no
  Docker, Redis, subprocess or HTTP module (Airplane Test, asserted); spike result recorded as pass
  or fail with the evidence.

**S1. Provider engines and the pin stamp** [context-service, migrations]
- Owns: `context-service/migrations/058_provider_engines.sql`,
  `src/implementations/pin_engine_snapshot.py` (new), `pin_provider_snapshot.py`,
  `pin_repository.py`, `provider_repository.py`, `mappers.py`, `seed_providers.py`,
  `routers/providers.py`, `routers/pins.py`, the `Provider*` and `CutPinRequest` models in
  `src/models/__init__.py`, and their tests.
- Accept: the same loop and params with `engine=pi` and `engine=cli` give different content hashes,
  and the same engine twice gives the same pin; every 4.2 refusal returns 422 with its `code` and
  names agent and provider; every agent node, nested loops included, carries the run's one engine;
  a `dry_run` cut with no engine succeeds and stamps nothing; a `cli` block without `bin` is
  refused at upsert; the migration backfills both row kinds and passes the `.semgrep/migrations/`
  pack; the built-in CLI provider row comes from the migration and `seed_providers.py` names no
  vendor; `scripts/tests/test_pin_wire_contract_columns.py` updated and green.

**S2. Publish rules** [context-service] (small; may be taken by the S1 implementer)
- Owns: `src/models/agent_wire.py`, `src/routers/agent_definitions.py`, the loop-publish validation
  file that checks slot names, and their tests.
- Accept: `submit_tool` with neither `output_contract.schema` nor `pi_extension` is a 422;
  `execution_environment.engines` accepts known ids only; a loop declaring a slot named `engine` or
  `sandbox_mode` is a 422; the four starter-kit agent files publish unchanged into an empty
  registry (test uses the real files).

**S3. Placement resolver and APIs** [orchestrator C#]
- Owns: `Application/Runs/SubmitRunRequest.cs`, `SubmitRun.cs`, `SubmitRunOutcome.cs`,
  `TaskRunStarter.cs`, new `Application/Runs/RunPlacement*.cs`, `Api/Services/GitHubIssuesService.cs`,
  `Api/Controllers/GitHubController.cs`, `JiraIssuesController.cs`,
  `Application/Projects/JiraIntakeOperations.cs`, `UpdateProjectConfig.cs`, `Settings*.cs`,
  `Core/Models/Project.cs`, `Infrastructure/Persistence/Project*.cs`, `Api/Controllers/Project*.cs`,
  the schema change for `default_engine`, and tests.
- Interface before implementation: `IRunPlacementResolver` returning
  `Result<RunPlacement, SubmitRunFailure>`.
- Accept: a table test of the precedence (request over project over platform default; none gives
  `EngineNotChosen`); the same for sandbox mode; the platform defaults are seeded `docker: pi`,
  `local: cli`, `codespaces: cli` and are settings rows, not constants in the resolver; the
  issue-run endpoint accepts and forwards `sandbox_mode` and `engine`; a requeued task with no
  stored engine gets one and its pin carries it; the submit response reports `placement`; the
  build's Semgrep gate passes; no business logic in controllers (`api.yaml`).

**S4. Studio engine choice** [frontend React/TS]
- Owns: `frontend/src/components/shared/goalSubmit/*`, `GoalSubmitModal.tsx`,
  `core/platformTypes.ts`, `core/executionTypes.ts`, `core/harnessTypes.ts`, `api/githubApi.ts`,
  the store files that carry platform settings and issue-run actions,
  `calm-studio/settings/SettingsSecurityPanel.tsx`, the project form, and tests.
- Accept: Engine is a single `ChoiceSelect` for the run (the native-select guard stays green);
  options come from platform settings (a test with a third, invented engine id shows it); changing
  sandbox mode re-applies the default only when the user has not chosen; the request body carries
  `engine`; the issue-run action carries `sandbox_mode` and `engine`; the F15 hint is gone; no
  vendor literal and no hard-coded engine list in `frontend/src/`; every file at or under 200
  lines; `npm run typecheck && npm test && npm run build`.

**S5. Engine from the pin** [worker]
- Owns: `factory/engines/selection.py` (new), `factory/agent_backend.py`,
  `factory/provider_binding.py`, `factory/composition/node_config.py`,
  `factory/cycle_provider_env.py`, `factory/tests/test_docker_engine_guard.py` and the
  provider-binding tests.
- Accept: `engine_for_node` reads only `resolved_engine`; with the stamp present, setting
  `FACTORY_AGENT_BACKEND` or `FACTORY_AUTH_MODE` in the environment changes nothing (test);
  `engine_env` layers common then engine variables, and returns `Err` when the provider lacks the
  engine block; the CLI binary name comes from the pinned provider block, with no default; the
  egress host list includes engine-block URLs; dispatch selects through the `ENGINES` table with no
  `if engine ==` chain; the legacy bridge is one named function that logs
  `engine_source=legacy_provider`; the risk scorer's environment-based selection is a second named
  function in the same module and is the only caller of it.

**S6. Neutral contract and launch plans** [worker]
- Owns: `factory/engines/contract.py`, `factory/engines/pi_launch.py`,
  `factory/engines/cli_launch.py`, `factory/engines/legacy_schemas/*.json`,
  `factory/agents/tool_policy.py`, `factory/generic_agent_setup.py`,
  `factory/generic_agent_runner.py`, `factory/artifact_materializer.py`, and their tests.
- Accept: each of the four shipped legacy definitions normalizes to an `AgentContract` whose schema
  equals its TypeBox schema (captured as a fixture before S14 deletes the TypeScript); a neutral
  definition of the same agent normalizes to an equal contract; `generic_agent_setup.py` contains
  no engine predicate; the three hard-coded paths are gone from the files this slice owns; an
  unknown custom `pi_extension` gives a launch plan on `pi` and an `Err` on `cli`; Tier 1 of S12
  passes; Tier 2 of S12 passes on the worker host.
- Merge gate (R2): the same task is requeued with the unchanged `build_feature` loop three times:
  on `pi` before this slice, on `pi` after it, and on `cli` after it. The three results are
  attached to the merge request. This is the proof that `coder@4`, `test_writer@4` and
  `pull_request_reviewer@1` run on both engines with nothing republished.

**S7. One submit path** [worker, some TypeScript]
- Owns: `factory/mcp_servers/role_submit_mcp.py`, `factory/engines/submit_staging.py` (new),
  `factory/agents/backends/claude_code.py`, `factory/agents/backends/pi.py`,
  `factory/docker/warm_mcp_cache.py`, and their tests.
- Accept: the 4.4 behaviors as unit tests on the server (second submit rejected, subset validation,
  unsupported keyword refused, description passed through); both backends stage the server through
  the same function; the server stays stdlib-only (import test); `pi.py` takes agent home from the
  toolchain and ends the slice shorter than it began.

**S8. Bash bounds** [worker, TypeScript]
- Owns: `factory/engines/bash_bounds.py` (new), `factory/agents/backends/_claude_env.py`,
  `factory/extensions/src/common/bounded_bash.ts` and its test, `factory/extensions/src/engine_tools.ts`
  (new) and its test.
- Accept: the three numbers exist in one Python module only; the TypeScript reads them from the
  environment and fails loudly when they are absent; the CLI launch carries the settings fragment
  and the values survive the sandbox env filter; the fossil header (F9) is gone and the reasons live
  beside the numbers; the setting names are recorded with the CLI version they were read from.

**S9. Failure classification** [worker]
- Owns: `factory/engines/failure.py` (new), `factory/role_runner.py`,
  `factory/agents/backends/_claude_stream.py`, and their tests.
- Accept: an "unknown model" result is one attempt and an `AgentExecutionError` whose message
  carries the engine's code and not the word "unreachable"; a 503 is retried within the existing
  budget; the classifier is a pure function tested from recorded stderr and stream samples of both
  engines; `role_runner.py` ends shorter.

**S10. Sandbox engine support and manifest** [worker, Docker] (smaller than first planned)
- Owns: `factory/agent_workspace/*`, `factory/engines/toolchain.py`,
  `factory/engines/support_check.py`, `factory/pipeline_setup.py`, `factory/cycle_checkpoint.py`,
  `factory/state.py`, `factory/docker/Dockerfile.sandbox-*`, `factory/docker/engines.json`,
  `factory/docker/entrypoint.sh`, the codespaces tests, `scripts/fake_codespaces_gh.py`.
- Not in this slice any more: installing the CLI engine in the images, a CLI version pin file, and
  any login-capability field.
- Accept: each refusal in D7 is raised before `create_sandbox` is called (a test double for
  `create_sandbox` that fails the test if reached); each driver exposes `engine_support` with the
  same signature; an unlabeled image is refused; the built image's label equals its manifest file
  and declares exactly `pi`; a guard test fails if a Dockerfile or `engines.json` contains an
  engine vendor's name; `support_check.py` has no branch on the sandbox mode's name (it compares
  declared sets); the toolchain is not written to checkpoints; `docker image inspect` stays inside
  `docker.py`; one live Codespace run on `cli` recorded.

**S12. Conformance suite** [worker, test]
- Owns: `factory/tests/test_engine_launch_conformance.py`,
  `factory/tests/test_engine_behavior_conformance_integration.py`,
  `factory/tests/_scripted_model_server.py`, `factory/tests/_engine_observation.py`, the CI job
  entry for Tier 1 in `.github/workflows/ci.yml`.
- Accept: every row of the D9 table is an assertion; both planted divergences are detected; a
  missing binary fails; Tier 1 runs in CI; Tier 2 runs in local mode on the worker host and takes
  the CLI binary name from an environment variable; stubs return real-shaped data and no test
  asserts on call counts.

**S14. Remove bridges, rename, guard rules** [worker]
- Owns: deletions and renames across the worker after everything else has merged;
  `.semgrep/factory/engine-selection.yaml` (new); `scripts/tests/test_guardrail_rules_fire.py`; the
  affected `AGENTS.md` files.
- Does: delete the legacy bridge and the old `require_engines_supported`; delete the per-agent `pi`
  extension files (their path strings live on as keys of the legacy-schema table, section 6);
  rename the three vendor-named backend modules and `should_use_*` symbols to `cli` names; delete
  `CONTAINER_AGENT_HOME` and `_DEFAULT_MCP_ADAPTER_PATH`. Optionally deactivate the CLI-bound test
  copies in the registry.
- New rules, each with a planted-violation test and a non-vacuity check: engine identity is read
  only in `factory/engines/selection.py`; no absolute toolchain path literal outside
  `factory/docker/`; no engine vendor literal in `factory/**/*.py`, the Dockerfiles or
  `factory/docker/engines.json`.
- Accept: the rules fire on planted violations and are clean on the tree; a pin without
  `resolved_engine` is refused with the requeue message; S12 still green.

**S15. Remove the unused recipe nodes** [worker]
- Owns: `factory/nodes/coder.py`, `test_writer.py`, `reviewer.py`,
  `factory/nodes/post_review_verdict.py`, a new home for the two helpers it imports from
  `reviewer.py` (`post_review`, `run_git_in`), `factory/roles/{coder,test_writer,reviewer}.yaml`,
  `factory/recipes/{coder,test_writer,reviewer}.yaml`, the tests of the removed nodes,
  `factory/nodes/commit_and_push.py` (its header cites `coder.py` by line), `factory/nodes/AGENTS.md`.
- First step, before deleting: prove "not in use" against the registry as well as the tree. Search
  the catalog rows' `function_ref` values and every published loop for the three node names.
  "The grep was clean" is not the check; a reference the search would have found must be planted
  and found first.
- Does not touch: `score_pull_request_risk.py`, its role and recipe, `run_role_with_schema`,
  `dispatch_role_agent` (F19).
- Accept: nothing imports the removed modules; `post_review_verdict` tests green; the kit's
  library-verify tests green; the `factory/` Semgrep packs green; the registry search result is
  attached.

---

## 9. Before any slice starts

The working tree has uncommitted changes in `factory/provider_binding.py`,
`factory/agent_workspace/codespaces.py`, `factory/agent_workspace/_codespaces_ssh.py`, two test
files, and the untracked `scripts/fake_codespaces_gh.py`. S5 and S10 own those files. Commit them
first (P0), or every worktree branches from a base that lacks them.

---

## 10. The user's answers, and what is still open

| # | Question | Answer | Effect on the design |
|---|---|---|---|
| 1 | Mixed-engine runs (`engine_by_agent`) | Cut from v1, API and Studio. | One engine per run (D1, 4.1, 4.6). The pin still stamps per node. |
| 2 | CLI engine in Docker images | Not yet. | Docker declares `pi` only; the manifest stays (D7). S10 shrinks. Risk R4. |
| 3 | Do Dockerfiles and manifests count as data for vendor names? | No. | Manifests use neutral ids only; the CLI binary name lives in the provider row (D3). Guard test in S10, rule in S14. |
| 4 | Republish neutral agent versions | No, if the existing ones run on both engines. | They do, through the legacy-schema table, which becomes long-lived (section 6, R11). S11 removed. S2 relaxed. |
| 5 | Recipe nodes | Not in use; remove. | S15. One live dependency found (F19), below. |
| 6 | `pi` in Codespaces | Not now. | S13 removed. Codespaces declares `cli` only. |
| 7 | Platform defaults | `docker: pi`, `local: cli`, `codespaces: cli`. | D1, S3. Risk R14. |
| 8 | Losing the extensions' prompt guidelines | Acceptable, gated by the before/after requeue. | Gate moved to S6. |

Still open, found while applying the answers:

- **O1. The risk scorer.** `score_pull_request_risk` is a starter-kit action and the last caller
  of the recipe path (F19). It is not a pinned agent node, so it has no `resolved_engine`, and it
  keeps choosing its engine from the environment. Options: turn it into a registry agent node so it
  is pinned like the others; or pass the run's engine to it through state. Until one is chosen,
  `run_role_with_schema`, `dispatch_role_agent` and the scorer's role and recipe files cannot be
  deleted, and one run can still contain a step whose engine the pin does not record.
- **O2. Tier 2 conformance in CI.** It needs both engine binaries. The sandbox image has one, and
  the repo may not name the other's package. Options: a CI runner with the CLI engine preinstalled;
  or keep Tier 2 as a required worker-host run. The design assumes the second until told otherwise.
