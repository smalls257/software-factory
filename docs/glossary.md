# Glossary

Plain-English definitions of the words the factory, its web UI and its API use. Where
the UI and the code use different words for the same thing, both are given ("shown in the UI
as ..."). For setup steps see [getting-started.md](getting-started.md); for what ships in the box
see [starter-library.md](starter-library.md) and the [starter kit](../starter-kit/README.md).

## How it fits together

You register a **project** (a name plus one or more GitHub repositories) and give it **tasks**.
When the scheduler picks up a task it starts a **run**. As the run starts, the context service cuts a
**pin**: a frozen copy of the **loop version** the task names, plus the exact agent versions,
providers, catalog nodes and skills it references. The run then executes in one or more
**cycles** (one pass through the loop, held by a worker under a **lease**). Each cycle walks the
pinned graph node by node, and every node it executes is recorded as a **step**. All of it
happens inside a per-run **sandbox**.

```
Project (repos, default loop, settings)
  └─ Task ("add a /healthz endpoint", loop name@version)
       └─ Run (one attempt; status queued -> running -> completed/failed)
            └─ Pin  = Loop version + agent versions + providers + catalog nodes + skills/plugins
                 └─ Cycle 1..N (leased to a worker; N = 1 unless the loop repeats)
                      └─ Steps (one per node executed) ... inside a Sandbox
                           (Docker container, local host, or Codespace)
```

Who does what: the **orchestrator** owns projects, tasks and runs; the **scheduler** starts them;
the **worker** claims cycles and executes them; the **context service** holds the registries
(loops, agents, providers, skills, ...) and cuts pins; the **web UI** sits over all of it.

## Work

**Project.** A named workspace that groups repositories, a default loop, slot overrides, an intake
filter and its tasks. Created in **Project & Intake**.

**Task.** One unit of requested work: a title, a description, a repository, the exact loop
(`name@version`) to run, optional loop params, and a priority. A task has a status
(Queued, Hold, Running, Completed, Failed, Cancelled); a Hold task waits for a person to release
it. A task that cannot be pinned fails with a recorded reason and never gets a run.

**Run.** One attempt to execute a task's loop. It records the status (queued, running,
waiting for a gate, completed, failed, cancelled), the pull request URL, the pin it used, and why
it failed if it did. A task can have several runs over time (see Requeue).

**Session.** *UI name only.* The Sessions workspace lists runs (plus items that need your
decision and trigger firings) grouped by what needs attention: "Needs Your Decision", "Running
Smoothly", "Failed & Cancelled", "Prod Observers (Read-Only)", "Completed & Merged". There is no
"session" object in the API; a session is a run. The **+ New Session** button opens the Submit Run
dialog, which creates a task and its first run.

**Step.** The record of one node executing within a run: node name, status, output, the commit it
produced, and which cycle it ran in. Shown in the UI as "Execution Steps".

**Cycle.** One pass through a loop's graph. Most runs have exactly one cycle. A loop declared with
`max_cycles` (and optionally a convergence test) repeats, and each pass is a numbered cycle. A
cycle is also the unit that a worker leases and that is checkpointed, so a crashed worker's cycle
can be picked up again.

**Cycle lease.** A worker's temporary claim on one cycle. The worker dials out to the orchestrator
over HTTPS, takes a lease (90 seconds), and must heartbeat (about every 20 seconds) to keep it. If
the lease lapses the cycle is handed to another worker, at most twice, and then the run fails.
Cancels reach the worker through its next heartbeat.

**Requeue.** Running a task again, from the session detail view or `POST /api/tasks/{id}/requeue`.
`startFrom` picks the starting point: **Main** (UI: "Start Over from Main") begins from a fresh
branch off main and its first push replaces any saved work; **SavedWork** (UI: "Continue Saved
Work") continues from the branch an earlier run pushed. A task that came from a trigger firing
cannot be requeued; re-fire the trigger instead. Requeueing cuts a new pin, so it picks up newly
published versions. See [Iterating on code](getting-started.md#iterating-on-code).

**Trigger.** A saved rule that starts a run without a person typing a task: it binds a loop
(exact `name@version`, never "latest") and a repository to a firing source (manual, cron, GitHub
issue, pull request, branch merge, workflow run, Jira transition or alert webhook). It can be
active or paused, can require approval before start, and can serialize or allow parallel runs.
Each event that reaches a trigger is recorded as a *firing* with an outcome (started, coalesced,
awaiting approval, and so on). Managed under **Automation Triggers**.

**Intake.** How outside issues enter the queue. Design happens outside the factory, as GitHub or
Jira issues; the **Project & Intake** workspace picks up the defined ones, with a Jira filter whose
intake mode is `manual_queue` (a person queues them) or `auto_run`. The factory then builds,
reviews, merges and deploys them.

## Composition

**Loop.** A named, versioned pipeline: a graph of nodes joined by edges, plus declared params and
outputs. It is the thing a task runs. Starter loops include `deliver_feature`, `build_feature` and
`review_pull_request`. Older names for the same idea still appear in code and UI: "lifecycle"
(`lifecycle_ref`, `lifecycles`) and "macro"/"child" loop in Studio.

**Loop version.** A published, immutable snapshot of a loop (`name@version`, version a whole
number). Changing a loop means publishing a new version. Publishing the same content again does
not create another one.

**Node.** One step in a loop graph, referenced as `kind:name@version` (for example
`agent:coder@4`). Every reference names an exact version.

**Node kinds.** Three kinds exist in a pinned closure:
- **Agent** node: runs an LLM agent from an agent definition.
- **Action** node: runs deterministic code (open a pull request, run checks, merge).
- **Loop** node (nested loop): runs another published loop; nesting is capped at three levels.

A **gate** is not a fourth kind. In a loop's source, `gate:` is an authoring spelling; when the
pin is cut it becomes an action node marked `suspends`, which pauses the run for a human decision
(see Gate / human approval).

**Edge and conditions.** An arrow from one node to another, optionally with a condition on state
fields (`error is_null`, `pr_classification eq auto_merge`, combined with and/or). After a node
runs, the edge whose condition holds is followed. A node that can fail should have an error
edge (`error is_not_null`); publish refuses graphs with dead ends. Studio's loop diagram hides
these **failure lines** by default and lists each node's failure target on its card ("on error →
publish_failed_work"); **Show failure lines** draws them. Dashed lines loop back to an earlier node.

**Entry node.** The node where a cycle starts (`entry_node` in the graph).

**END.** The special edge target that finishes the cycle.

**Phase.** A named stage inside a *phased* loop, such as `deliver_feature`'s Discovery, Build,
Deploy and Observe. Each phase runs a child loop, and a phase gate decides whether the run moves
on. At pin time phases become edges between their child loops, and the gate only checks that
there was no `error`. Shown in the UI as "Stage" or "Lifecycle Composition". Projects themselves have no phase.

**Slot.** The authoring-side name for a loop param: `slot("stack", type="enum", ...)` in the
loop source. A `${stack}` placeholder in the graph is replaced with the bound value when the pin
is cut. Project settings call the values "slot overrides" (UI: "override slots").

**Params.** Values a loop takes, each with a name, type (such as enum, string or
`lifecycle_ref`), default and description. Bound at submit time ("Loop Params (JSON)"), by a
project's slot overrides, or by a trigger's bindings, and stored in the pin as `bound_params`.
"Params" also names two other things: a node's own settings inside the graph (for example
`max_reworks`) and an agent's prompt inputs (such as `workspace` and `task`).

**Pin.** A frozen copy of a loop version and everything it references, cut when a run starts, so
a run never changes underneath itself. It records exact versions of every agent, catalog node,
nested loop, provider and attached skill, plugin and prompt. A pin that resolves to identical
content is shared. Cutting fails, naming the cause, if anything does not resolve (an agent with no
model, an inactive provider, a missing attachment). Studio's **Validate Pin** runs the same
checks without writing anything.

**Closure.** The contents of a pin: every node (with its full resolved configuration), edge, and
nested closure the run needs. It is passed to the worker as data, so the worker never looks up a
"latest" version during a run. A run's drawer shows it as the **Loop Recipe** card, which opens
the pinned loop version in Studio.

**Content hash.** A fingerprint of a loop version's or pin's content. Two identical pins share one
hash, and a run records the hash of the pin it used.

**Namespace.** A label that scopes registry entries (agents, loops, pins, skills, prompts,
plugins, artifact sources). The default is `local`. The Org Registry has a namespace selector.
Catalog nodes, tools, MCP servers and providers are not namespaced.

**Catalog.** The registry of reusable action nodes. Shown in the UI as the "Tools & Action Nodes
(Git)" tab in Studio and in the API as `/catalog`.

**Catalog node.** One entry in the catalog: a named, versioned action with the state fields it
reads and writes, its defaults, and a type (`action`, `gate` or `evaluator`). That type is
a catalog classification; it is separate from a loop node's kind. The built-in ones are Python
modules in `factory/nodes/` and `factory/catalog_nodes/`, seeded from manifests at boot.

**Script node.** A catalog action defined by Python source stored in the registry instead of by a
built-in function. It runs inside the run's sandbox: state in as JSON on stdin, a JSON object of
state changes out on stdout, 600 second timeout. With no sandbox it fails rather than running on
the worker host.

**Starter kit / starter library.** The kit is the `starter-kit/` folder: agents, loops, skills and
prompts that the context service syncs at boot. The library is the kit plus the built-in
catalog actions. Never hand-edit the generated files; see
[starter-library.md](starter-library.md).

**State and state fields.** State is the data a cycle carries from node to node (for example
`error`, `branch`, `pr_url`, `check_outcome`). A **state field** is a registered name and type for
one piece of it (Studio's "State Fields" drawer). Nodes declare which fields they read and write;
edge conditions read them. A loop's *outputs* are the state fields it hands back.

## Agents

**Agent definition.** A registry entry that describes an agent node: description, prompt, params,
model binding, attached skills and tools, output contract, and execution environment. Authored
in Studio's **Agents** tab ("Agent Builder"); API `/agent-definitions`.

**Agent version.** Each publish creates a new immutable version. Omitting the version assigns the
next number; resubmitting identical content returns the existing one; reusing a version number
with different content is a 409.

**Prompt (agent).** The text an agent is given. The **system prompt** sets role and rules; the
**task template** is rendered with the node's params for the specific job. Not the same as a
Prompt in the registry (see Extensions).

**Model binding.** The agent's chosen provider and model. An agent must declare a model; if no
provider is named, the default provider is used.

**Provider.** A registry entry for where the model runs: display name, base URL, environment
values for the engine and the list of available models. Edited in **Settings**. One provider is
the default. The provider is copied into the pin, so a run uses the provider as it was when the
pin was cut.

**Engine.** The program that actually runs an agent. **pi** is the default open agent runtime and
works with any configured provider. The **CLI engine** is the Claude Code command-line tool,
selected when the agent's provider is a Claude one (or its environment says so). Which engine an agent uses follows from its
provider, not from a setting on the agent. Each step's engine and launch options are recorded.

**Output contract.** What an agent must hand back: the name of a **submit tool** and the file it
writes (for example `submit_coder_report` and `.pi-output/coder.json`). Drives the schema the
report is validated against.

**Submit tool.** The platform-provided tool an agent calls to report its result in the shape the
output contract requires. The agent calls it instead of printing JSON in its reply.

**Tools (allow-list).** The built-in tools an agent may use, named neutrally: `read`, `grep`,
`find`, `ls`, `bash`, `edit`, `write`, `notebook`, `web` (MCP tools as `mcp:<server>/<tool>`).
Studio shows "Allowed Tools"; none selected means the engine default. A name an engine cannot
express is an error, not silently ignored. Not the same as a registry Tool (see Extensions).

**Read-only paths.** Folders an agent may look at but not change, a list in the agent's execution
environment (`["."]` means the whole workspace). After the agent runs, the platform compares the
folders and undoes any change. Enforced in a container or, without one, in the run's workspace.

**Observer mode.** A run-wide setting (`execution_mode: observer`) that makes the whole workspace
read-only and makes the repository optional, for watching production rather than changing code.
Shown in the UI as "Observer run" when submitting and "Prod Observers (Read-Only)" in Sessions.
Studio's "Read-Only Observer" workspace access on a single agent is the same as read-only paths
set to `["."]`; it is a per-agent setting, not a loop mode.

**Max retries.** An agent's `max_retries` (0 if unset): how many extra attempts it gets after a
failed attempt, such as an invalid or missing report. Separate from loop-level rework edges.

**Turn budget.** Limits that stop a runaway agent: 50 model turns (`PI_MAX_TURNS`) and 1500
seconds (`PI_TURN_BUDGET_SECONDS`) by default. These come from the environment, including a
provider's environment values, and are not fields on the agent definition.

## Extensions

**Skill.** A named, versioned set of instructions (and files) an agent can load, with an optional
list of tools it needs. Skills come from an artifact source and attach to agents by name.

**Prompt (registry).** A reusable, named prompt template with parameters, synced from an artifact
source and attachable to agents ("Attached Prompts (from Git)").

**MCP server.** A registered Model Context Protocol server (a command to run, or a URL) that
offers extra tools to agents. Attach one to an agent by name; the platform discovers what it
offers.

**Tool (registry).** A single capability exposed by an MCP server, recorded with its input schema
and unique within that server. Distinct from the neutral built-in tool names above.

**Plugin.** A bundle of skills, commands and other parts, either synced from Git (`git_bundle`) or
external. The pi engine loads a plugin's skills and MCP servers and reports parts it cannot use;
the CLI engine loads the whole plugin.

**Artifact source (git sync).** A registered Git repository (URL, branch, path prefix, optional
auth) that skills, prompts and plugins are read from. Shown in the UI as a "Git Source" in the Org
Registry. Each sync records the commit, status and any error; oversized artifacts are a sync error,
never truncated.

**Materialization.** Turning an attached skill or plugin into real files in a per-run folder
outside the repository, then pointing the engine at it (`--skill` for pi, `--plugin-dir` for the
CLI engine). Keeping the files outside the repository means a commit step cannot publish them.

## Running

**Sandbox.** The isolated place a run's agents and checks execute, created for the run and
destroyed afterward.

**Sandbox mode.** Where the sandbox lives:
- **Docker** (default in the compose file): a per-run container with an egress allow-list. Runs
  **pi agents only**; a loop containing a CLI-engine agent is refused before any sandbox starts.
- **Local**: the worker's own host, with no egress allow-list and no container. Allows **pi or the
  CLI engine**. Pick **Local** in the Submit Run dialog, or send `"sandbox_mode": "local"` to the API.
- **Codespaces**: a GitHub Codespace. Allows **pi or the CLI engine**.

See [Sandbox modes](getting-started.md#sandbox-modes).

**Egress allow-list.** The outbound hosts a Docker sandbox may reach through its proxy: GitHub and
package hosts by default, plus the host of every provider pinned in the run. Local mode cannot
enforce one and refuses to be given one.

**Worker.** The Python `factory-worker` service. It claims cycle leases, builds the sandbox, walks
the pinned graph, and checkpoints and completes cycles. It only makes outbound HTTPS calls.

**Orchestrator.** The C# API service that owns projects, tasks, runs, cycles, triggers, webhooks,
the GitHub integration and the live streams to the UI.

**Scheduler.** The C# service that starts queued tasks (up to a concurrency limit; the pin is cut
as the run starts) and also fires cron triggers and processes trigger events.

**Context service.** The Python FastAPI service that holds the registries (loops, agents,
providers, skills, MCP servers, catalog), cuts pins, compiles context for agents and stores
memory.

**Gate / human approval.** A node that pauses the run until a person approves or rejects (in the
UI, on GitHub, or by merging the pull request). The run waits in a "waiting for gate" state and
holds no worker or sandbox; it resumes when the decision lands. A rejection's reason goes back to
the coder in the starter loop. Two other things share the word: a *phase gate* (the check between
phases) and a node's *gate policy*, which says what to do when a checking node itself cannot
reach a verdict (`fail_closed`, `fail_open` or `route_to_human`).

**Auto-merge.** Merging a pull request without a person, allowed only when its risk score says so
and the repository's `.factory/merge-policy.yaml` has opted in (off by default).

**Risk score.** The `score_pull_request_risk` node's judgment of a pull request from lines
changed, file patterns, directory spread and review findings, plus an optional model check. The
result (`pr_classification`) routes to auto-merge or to a human gate.

**Deploy.** Loops that ship merged code, such as `run_github_deploy` and the SSH and local Docker
deploy loops with rollback, built from catalog nodes that deploy, check health and roll back. In
`deliver_feature` it is the third phase.
