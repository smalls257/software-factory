# Infrastructure Layer — AGENTS.md

See root `CLAUDE.md` for global principles. This file covers rules specific to the
Infrastructure layer.

## Purpose

Infrastructure is the **Buffer**. Every technology we depend on — Postgres, Redis,
HTTP clients, subprocesses, YAML files — is an adapter here. Core defines the port; this layer
translates it to a real-world tool. Nothing upstream (Application, Api) may know which tool
fulfils which port.

## Principles at this Scale

- **Anchor** — Adapters translate to and from domain models without changing meaning; SQL
  columns map to domain fields; event payloads preserve the business fact.
- **Shield** — Any adapter can be swapped (`InMemoryEventBus` ↔ `RedisStreamsEventBus`) with
  no change upstream.
- **Filter** — Technology noise (BUSYGROUP, Dapper dialects, transport envelopes) stops here.
- **Buffer** — This layer *is* the Buffer. Core passes the Airplane Test because this code exists.
- **Sensor** — Adapters are the I/O boundary; structured telemetry is non-negotiable. A DB
  call you can't trace is a Black Box.
- **Engine** — Pooling, batching, caching, retries are the adapter's job. Upstream layers
  should never need to tune performance because an adapter leaked its cost.

## What Belongs Here

- **Repository adapters** in `Persistence/` — one class per Core repository port, Dapper + Npgsql.
- **Event bus adapters** in `Events/` — one class per transport (`InMemoryEventBus`,
  `RedisStreamsEventBus`) implementing `IEventBus`.
- **External service clients** — HTTP clients for context service, GitHub.
  One client per external system.
- **Subprocess adapters** — `ConversationProcessManager`, etc.
  Anything that shells out lives here.
- **In-memory state stores** that back a Core port (`PendingTurnStore`, `PendingResponseStore`)
  when a real implementation would otherwise require a database.

## What Does Not Belong Here

- No `ICommandHandler`, no Mediator dispatch — use cases live in Application.
- No ASP.NET controllers, SignalR hubs, or HTTP routing — that's Api.
- No decision-making. An adapter translates; it does not choose. If the adapter is branching
  on domain state to produce different domain outcomes, that logic belongs in Application.
- No new public interfaces. Implement ports defined in Core (or Application-local ports).

## Result & Maybe Contract

- Adapters honor the port's contract exactly. If `IXxxRepository.GetByIdAsync` declares
  `Maybe<Xxx>`, the adapter returns `Maybe.None` on not-found — never `null`, never an exception.
- Adapters translate technology exceptions into domain `Result.Failure` only when the Core port
  declares a `Result<T>` return. Otherwise, let technology exceptions propagate; Application
  decides how to treat them.
- Infrastructure may use CSFE internally for its own composition (e.g. `Result.Try(...)` around
  a DB call), but the external contract is what the port declares.

## Observability Contract

- Every adapter takes `ILogger<TAdapter>` via primary-constructor injection.
- Every I/O call logs at `Debug` on entry with the operation name and correlation IDs
  (run/task/project GUID, stream name).
- Every I/O failure logs at `Error` with the operation name, correlation IDs, and the
  exception (structured, not interpolated).
- Retries and fallbacks are visible: log at `Warning` when a transient failure is being
  retried; log at `Information` when a fallback path is taken.
- No adapter silently converts a failure into a default value (e.g. "on parse failure return
  `DateTime.UtcNow`"). If the input is malformed, surface it.

## Naming Rules

- **Adapters** are named `{Technology}{Capability}` where the capability matches the port:
  `RedisStreamsEventBus` (port `IEventBus`), `HttpPinClient` (port `IPinClient`),
  `PostgresTaskRepository` (port `ITaskRepository`). The technology prefix is the only place
  the tool's name should appear in a type name.
- **Options types** use the `Microsoft.Extensions.Options` pattern: `PiConversationOptions`. Consumed via `IOptions<T>`.
- **Folders** group by capability, not by technology family. `Persistence/` holds all Postgres
  repos; `Events/` holds all bus implementations. A new capability (e.g. blob storage)
  gets its own folder.

## Testing Rules

- Integration tests are the primary check here. Unit tests exist only for pure translation
  logic that has no I/O (e.g. a payload mapper).
- Each adapter has at least one integration test that exercises the full Core port contract
  against the real technology (Postgres container, Redis container).
- Tests live in `tests/FactoryOrchestrator.Tests.Integration/{Capability}/{Adapter}Tests.cs`.

## Architectural Rules

| ID              | Rule |
|-----------------|------|
| `ORCH-INFRA-R001` | (prose — `.csproj` XML not scanned by Semgrep) Infrastructure's `ProjectReference` set is exactly `{FactoryOrchestrator.Core}`. No reference to Application, Api, or Mcp. |
| `ORCH-INFRA-R002` | No type in Infrastructure has a `using` for `FactoryOrchestrator.Application`, `FactoryOrchestrator.Api`, `FactoryOrchestrator.Mcp`, `MediatR`, or `Mediator`. |
| `ORCH-INFRA-R003` | Every public class in Infrastructure implements at least one interface from `FactoryOrchestrator.Core.Interfaces` or an Application-defined port. No public class without a corresponding upstream port. |
| `ORCH-INFRA-R004` | Adapter class names start with the technology prefix followed by the capability (`Redis…`, `Postgres…`, `Subprocess…`, `Http…`). Technology names never appear in Core or Application. |
| `ORCH-INFRA-R005` | No adapter contains a `catch (Exception)` (or untyped `catch`) block that returns normally without logging at `Error` with the operation name. Narrow the catch or re-throw. |
| `ORCH-INFRA-R006` | All SQL is parameterized via Dapper (`@param`) or equivalent. No string concatenation or interpolation into SQL bodies. |
| `ORCH-INFRA-R007` | Repository adapters receive connection access via `NpgsqlDataSource` or a typed factory, not a raw `string connectionString`. |
| `ORCH-INFRA-R008` | Every adapter method that performs I/O logs at `Debug` on entry (operation + correlation IDs) and at `Error` on uncaught failure. |
| `ORCH-INFRA-R009` | Adapters honor the `Maybe<T>` / `Result<T>` contracts of the ports they implement. Technology-specific "not found" signals (`null`, empty row) become `Maybe.None`; technology errors with named domain meaning become `Result.Failure(...)`. |
| `ORCH-INFRA-R010` | One public class per file. Nested private helpers are fine. |
| `ORCH-INFRA-R011` | Multiple implementations of the same port are siblings in the same folder. Selection between them is an Api-layer DI decision, never a conditional inside an adapter. |
| `ORCH-INFRA-R012` | No adapter branches on domain state to produce a different domain outcome. Translation only. |
| `ORCH-INFRA-R013` | `ILogger` calls use structured placeholders; no interpolation, `string.Format`, or concatenation. |

## Example — Good

`Events/RedisStreamsEventBus.cs` is close to the target shape: one adapter, one Core port,
Redis idiosyncrasies (`BUSYGROUP`, `StreamPosition`) absorbed internally, upstream sees only
`IEventBus`.
