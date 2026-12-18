# Application Layer — AGENTS.md

See root `CLAUDE.md` for global principles. This file covers rules specific to the Application
layer.

## Purpose

Application is where **business decisions happen**. Each use case — creating a task, approving
a gate, advancing a project phase — is a thin, named handler that composes Core ports.

## Principles at this Scale

- **Anchor** — Command names *are* the catalog of what the system can be asked to do.
- **Shield** — Each handler is an atomic, replaceable use case with no handler-to-handler calls.
- **Filter** — Handler bodies read as a domain narrative: fetch, decide, act, emit.
- **Buffer** — Handlers depend only on Core ports; no infrastructure leaks in.
- **Sensor** — Every decision point emits structured telemetry (log, event, or both). A handler
  that runs without leaving a trace is a Black Box.
- **Engine** — Handlers do one round trip per port unless a genuine batch is required; no N+1s.

## What Belongs Here

- **Commands / Queries** — records describing user intent (`CreateTaskCommand`,
  `ApproveGateCommand`).
- **Handlers** — sealed classes implementing `ICommandHandler<TCommand[, TResponse]>`.
- **Cross-handler services** (e.g. `PhaseTransitionService`) when two or more handlers share
  decision logic. Interface in the same file.
- **Application-local ports** (e.g. `ITaskStatusNotifier`) — contracts the handlers need the
  outside world to satisfy. Interface here; implementation in Api or Infrastructure.

## What Does Not Belong Here

- No SQL, Dapper, Npgsql — talk to `IXxxRepository`.
- No Redis, HTTP, SignalR calls — talk to `IRunControl`, `IEventBus`, `ITaskRunStarter`, etc.
- No JSON/YAML/XML parsing of persisted payloads — the format's owner parses it.
- No `HubContext<T>` — SignalR is an Api-layer concern; expose a notifier port instead.
- No defensive `catch (Exception)` that swallows and logs.

## Result & Maybe Contract

- Use `Result<T>` / `Result<T, TError>` from `CSharpFunctionalExtensions` when an operation has
  meaningful, named failure modes the caller must branch on.
- Use `Maybe<T>` from the same library for reads that may legitimately return nothing. Never
  `T?` on a handler return.
- Still throw — and let Mediator propagate — for true programmer errors (impossible state,
  contract violations). Don't turn an `ArgumentNullException` into a `Result.Failure`.
- `.Match`, `.Bind`, `.Map` at call sites. Don't `.Value.Value.Value` past a failed `Result`.

## Observability Contract

- Every handler receives `ILogger<THandler>` via primary-constructor injection when it logs.
- Log messages use **structured placeholders** (`"Created task {TaskId} for project {ProjectId}"`),
  never interpolation (`$"Created task {id} ..."`). Placeholders must carry the correlation IDs
  relevant to the use case.
- Entry to a handler that mutates state is logged at `Information`. Decisions that branch on
  configuration (gates, approvals, rewinds) are logged at `Information` with the decided value.
- Failures that return a `Result.Failure` are logged at `Warning` with the failure reason.
  Exceptions that escape are logged at `Error` — but prefer not to catch them here.
- Every cross-boundary emission (`IEventBus.PublishAsync`, notifier calls) carries the
  correlating entity ID in the payload. No anonymous events.

## Naming Rules

- **Commands:** `{Verb}{Noun}Command` — `CreateTaskCommand`, `UpdatePhaseCommand`.
- **Handlers:** `{Verb}{Noun}Handler` — `CreateTaskHandler`.
- **Files** mirror the capability: `CreateTask.cs`, `ApproveGate.cs`. One capability per file;
  tightly related pairs (approve/reject) may share a file.
- **Services:** `{Capability}Service` paired with `I{Capability}Service` in the same file.
- **Ports to the outside:** `I{Capability}{Role}` — `ITaskStatusNotifier`.

## Testing Rules

- Unit tests live in `tests/FactoryOrchestrator.Tests.Unit/{Aggregate}/{Handler}Tests.cs`.
- Test doubles implement Core interfaces as **stubs that return real-shaped data**, not mocks
  that assert call counts.
- One test file per handler. Each test asserts an observable outcome: state change, event
  published, downstream port invoked with correct args, or a `Result.Failure` with the
  expected error.
- No handler is considered complete without at least one happy-path test, one `Result.Failure`
  test, and — for observability-sensitive handlers — one assertion that the decision was logged.

## Architectural Rules

| ID              | Rule |
|-----------------|------|
| `ORCH-APP-R001` | The Application project references only `FactoryOrchestrator.Core`, `Mediator.Abstractions`, `Microsoft.Extensions.Logging.Abstractions`, and `CSharpFunctionalExtensions`. No other project or package references. |
| `ORCH-APP-R002` | No type in Application has a `using` for Dapper, `Temporalio`, `StackExchange.Redis`, `Microsoft.AspNetCore.*`, `Npgsql`, `Microsoft.Extensions.Logging` (non-`.Abstractions`), or any concrete HTTP client. |
| `ORCH-APP-R003` | Every command/query type is a `record` implementing `ICommand`, `ICommand<TResponse>`, or `IQuery<TResponse>`. |
| `ORCH-APP-R004` | Every handler type is a `sealed class` implementing `ICommandHandler<TCommand[, TResponse]>` or `IQueryHandler<TQuery, TResponse>`. |
| `ORCH-APP-R005` | Command/query names end in `Command` or `Query`; handler names end in `Handler`. File names match the capability. |
| `ORCH-APP-R006` | Handler constructor parameters are typed as Core interfaces or Application-local ports. No concrete class types except `ILogger<THandler>`. |
| `ORCH-APP-R007` | No handler or service body contains a bare `catch (Exception)` (or untyped `catch`) that returns normally. Narrow the catch or let it propagate. |
| `ORCH-APP-R008` | No file under `Application/` calls `JsonDocument.Parse`, `JsonSerializer.Deserialize`, `YamlDotNet.*`, or equivalent on persisted data. |
| `ORCH-APP-R009` | Handler files stay ≤ 150 lines and contain at most two closely-related command/handler pairs. |
| `ORCH-APP-R010` | Every Application-defined service declares an interface in the same file; the class is `sealed`; dependencies are primary-constructor parameters. |
| `ORCH-APP-R011` | Handler return types expressing a domain failure use `Result<T>` or `Result<T, TError>` from `CSharpFunctionalExtensions`. No domain failures as exceptions; no `null` to signal failure. |
| `ORCH-APP-R012` | Handlers that read data that may not exist propagate `Maybe<T>` or convert it via `.ToResult(error)`. No `?? throw` patterns. |
| `ORCH-APP-R013` | `ILogger` calls use structured placeholders (`{TaskId}`) only. No string interpolation, no `string.Format`, no `+` concatenation in log messages. |
| `ORCH-APP-R014` | Every emission to `IEventBus`, notifier, or activity logger includes a correlation ID (task/run/project GUID) in the payload or arguments. |

## Example — Good

`Runs/ApproveGate.cs` is the target shape: two tightly-paired records, two `sealed` handlers,
dependencies injected via primary constructor, every branch either calls a Core port or fails
with a clear reason. Once migrated to the CSFE contract, the `?? throw` becomes
`(await runs.GetByIdAsync(cmd.RunId, ct)).ToResult($"Run {cmd.RunId} not found")` and the
status guard becomes a `.Ensure(r => r.Status == RunStatus.Running, ...)`.
