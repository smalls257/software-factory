# Software Factory — Claude Code Standards

## Architecture

This is an event-driven, cycle-leased AI delivery platform. Every node in a Loop (coder, gate, pr,
reviewer, catalog nodes, etc.) must be independently testable and atomically replaceable without
touching anything else. When in doubt, make the unit smaller and the interface cleaner.

The stack:
- **C# .NET 9 Orchestrator + Scheduler** (`FactoryOrchestrator.Api` + `FactoryOrchestrator.Scheduler`) — task lifecycle, project & trigger management, cycle-lease dispatch, webhook handling, GitHub API, and SignalR real-time streams
- **Python `factory-worker`** — outbound HTTPS cycle-lease pipeline (`worker_loop` / `cycle_runner`) executing pinned Loop closures and isolated PI-agent / catalog nodes inside per-run Docker or Codespaces sandboxes
- **Python FastAPI Context-Service** — context compilation, memory curation (Postgres + Qdrant + Graphiti/FalkorDB), provider & agent registries, and Loop/Pin/Catalog composition APIs
- **React 19 + TypeScript + Vite 6 Calm Studio SPA** — 4-shell frontend (`frontend/`, reverse-proxying `/api`, `/hubs`, and `/context-api`)

---

## Code Style

### Structure

- **Top-down reading order:** high-level entry points first, helpers below. The top of a file
  should read like a summary of what it does.
- **15-line limit per function.** If a function exceeds this, extract a named helper. The name
  of the helper is part of the documentation.
- **Max 3 levels of indentation.** Deeper nesting is a signal to extract a function or invert
  a condition and return early.
- **One job per function.** If you find yourself writing "and" to describe what a function does,
  split it.

### Naming

- Use business-domain verbs: `ReviewPrAsync`, `CreateRevisionTask`, `ScaffoldRevisionWorkflow`
  — not `HandleData`, `ProcessItem`, `DoThing`.
- Variables describe their content and state: `matchingProjects`, `expiredGoals`,
  `pendingRevisionTasks` — not `list`, `result`, `data`.
- Python: snake_case. C#: PascalCase for public members, camelCase for locals. Don't mix.

### Comments

- **Forbidden:** comments that describe what the code does (`// loop through tasks`).
- **Required:** comments that explain *why* — business rules, non-obvious constraints,
  intentional trade-offs, known limitations.
- If you feel the urge to write a "what" comment, rename the variable or extract a function
  instead.

---

## Complexity Guardrails

- **Cyclomatic complexity < 15** per function. At 15+ you're writing a function that's hard
  to test and hard to reason about under change.
- **Classes/modules > 200 lines** are a warning sign. Suggest a decomposition before
  continuing.
- **No God Classes.** If a class knows too much about other classes, it belongs in a
  coordinator layer, not a domain layer.
- **Interface before implementation** in C#. Dependency injection is the default — not because
  it's fashionable, but because this codebase has multiple execution environments (local,
  Docker sandbox, Codespaces, background scheduler) and the seam matters.

### Result Objects

Prefer functional result types over `None`/`null` returns or exceptions for operations that
have meaningful failure modes. The distinction matters:

- `None`/`null` from a DB query is ambiguous — did the record not exist, or did the query fail?
- A result type makes the caller handle both cases explicitly at the call site.

Use result types when:
- A repository or service method might legitimately find nothing vs. fail to look
- An operation has multiple named failure modes the caller needs to branch on
- You want to propagate failure context (reason, code) without raising/throwing

Don't use result types for:
- True programmer errors (invalid arguments, unexpected state) — raise/throw
- Simple CRUD that either works or raises (no meaningful branch at the call site)
- Async pipeline runners where unexpected infrastructure exceptions already propagate to the cycle-lease supervisor

**C# — use throughout the orchestrator:**

```csharp
// Carry success value or a failure reason — no exceptions for expected outcomes
public readonly record struct Result<T>
{
    public bool IsSuccess { get; }
    public T? Value { get; }
    public string? Error { get; }

    private Result(T value) { IsSuccess = true; Value = value; }
    private Result(string error) { IsSuccess = false; Error = error; }

    public static Result<T> Ok(T value) => new(value);
    public static Result<T> Fail(string error) => new(error);
}
```

**Python — use throughout the factory and context-service:**

```python
from dataclasses import dataclass
from typing import Generic, TypeVar

T = TypeVar("T")

@dataclass(frozen=True)
class Ok(Generic[T]):
    value: T

@dataclass(frozen=True)
class Err:
    error: str

type Result[T] = Ok[T] | Err  # Python 3.12+; use Union[Ok[T], Err] for 3.11
```

Call sites use structural pattern matching:

```python
match result:
    case Ok(value):
        # use value
    case Err(error):
        # handle failure — log, propagate, or return a new Err
```

For async node functions that return `FactoryState`, surface failures by setting
`state["error"]` and returning early rather than wrapping the entire state in a Result.

---

## Static Analysis

**Semgrep** enforces architectural rules at build time, pre-commit, and CI. Rule packs live under
`.semgrep/` at the repo root, one directory per surface: `orchestrator/`, `context-service/`,
`factory/`, `sandbox/`, `sdk-runtime/`, `migrations/`, and `vocabulary/`.

1. **Pre-build gate.** `orchestrator/Directory.Build.targets` runs the `orchestrator/` pack against
   `orchestrator/src/` and the `context-service/` pack against the repo root — every `dotnet build`
   runs both first and fails on any violation.
2. **Pre-commit & CI gates.** `scripts/hooks/pre-commit` and `.github/workflows/ci.yml` (`semgrep-python`
   job) run `factory/`, `sandbox/`, `sdk-runtime/`, `migrations/`, and `vocabulary/` across the Python
   packages, scripts, and schema migrations, with planted-violation tests in
   `scripts/tests/test_guardrail_rules_fire.py` and non-vacuity checks in
   `scripts/tests/test_no_vacuous_semgrep_packs.py`.

**When adding or modifying code:**
- Never bypass the Semgrep gate (`SKIP_SEMGREP=1` is break-glass only; don't use it to hide a violation)
- If a rule fires on your change, fix the violation — do not suppress the rule
- If a rule is wrong (false positive), update the rule file and explain why in the PR

**When adding a new architectural rule:**
1. Write the Semgrep YAML in the rule pack for the surface it governs (`.semgrep/<surface>/*.yaml`)
2. Verify it fires on the intended pattern: `semgrep scan --config .semgrep/<surface>/ <target-path> --error`
3. Add a planted-violation test in `scripts/tests/test_guardrail_rules_fire.py` and fix any existing violations before merging

---

## This Codebase Specifically

- **Pipeline nodes are atomic units.** A node receives `FactoryState`, returns `FactoryState`,
  and has no side effects outside that contract except explicit I/O (git, GitHub API, Redis
  events). Keep it that way.
- **Don't add error handling for things that can't happen.** The pipeline already has retry
  and gate logic. Don't defensively catch exceptions that should propagate.
- **Stubs over mocks in tests.** Return real-shaped data from test doubles. Tests that assert
  on mock call counts are usually testing the wrong thing.
- **Fire-and-forget is a code smell in the orchestrator** unless the operation is genuinely
  optional (e.g., scaffolding a workflow file, posting a PR comment). If the result matters,
  await it.
- **The revision loop is ephemeral.** When a PR review requests changes, a new task is created
  and the pipeline runs fresh on the existing branch. There is no long-lived waiting state.
  Don't design around one.

### Local iteration

The Python services run **baked** source from the image (`/opt/factory_pkg`), so a source edit
normally needs a full image rebuild. `docker-compose.dev.yml` bind-mounts the working tree over
it, turning a 3–5 minute rebuild into a ~20 second restart:

```
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d factory-worker
docker compose -f docker-compose.yml -f docker-compose.dev.yml restart factory-worker
```

It is deliberately *not* named `docker-compose.override.yml` — compose auto-loads that name, and
silently running working-tree code makes "did I rebuild?" unanswerable. The orchestrator and
scheduler are compiled C# and always need a rebuild.

To exercise the pipeline, requeue an existing task (~10 min) rather than driving the UI (~25 min):
`POST /api/tasks/{id}/requeue` on the orchestrator (host port **5085**, not 8080). Each run cuts
an immutable Loop pin closure at start, so requeueing after publishing a new Loop/Agent/Catalog
version picks up the updated definitions cleanly.
