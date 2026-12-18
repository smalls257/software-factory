# Api Layer — AGENTS.md

See root `CLAUDE.md` for global principles. This file covers rules specific to the Api layer.

## Purpose

Api is the **inbound edge**. HTTP, SignalR, and webhook traffic enter the system here and are
translated into commands dispatched to Application handlers. The layer holds zero domain logic;
its job is translation and transport. Outbound edges (pushes back to the UI, cross-service
notifications) also sit here when they require ASP.NET types (`IHubContext`).

## Principles at this Scale

- **Anchor** — Route names describe user-facing capabilities (`POST /api/runs/{id}/approve-gate`),
  not internal operations.
- **Shield** — Controllers are thin shells; the transport can be swapped (REST → gRPC,
  SignalR → WebSockets) without touching Application or Core.
- **Filter** — Controllers translate HTTP → Command. Hubs translate RPC → subscription. Nothing
  else belongs here.
- **Buffer** — Api is the inbound Buffer. Infrastructure is the outbound Buffer. Together they
  isolate Core/Application from every external protocol.
- **Sensor** — Request entry, failure, and correlation IDs are logged at every action. Hubs and
  background services make their lifecycle visible.
- **Engine** — Backpressure lives here: response streaming, SignalR push cadence, no heavy
  synchronous work on the request thread.

## What Belongs Here

- **Controllers** in `Controllers/` — one per resource (`TasksController`, `RunsController`).
  Each action: parse route, dispatch a command/query via `IMediator`, translate the result
  to `IActionResult`. That's it.
- **SignalR hubs** in `Hubs/` — group subscription/unsubscription methods only.
- **Notifier adapters** in `Services/` — implementations of Application-defined ports that
  require ASP.NET types (`SignalRPhaseChangeNotifier`, `SignalRChatStreamingNotifier`).
- **Background services** (`BackgroundService`) in `Services/` — subscribe to event sources,
  dispatch commands, or translate inbound signals to outbound pushes. They hold no decisions.
- **`Program.cs`** — DI wiring, middleware, configuration providers. Composition root.

## What Does Not Belong Here

- No direct repository access from controllers. Go through `IMediator` and an Application handler.
- No Redis, Dapper, HTTP-client calls — Infrastructure owns those.
- No business decisions. If a controller or service is branching on domain state to choose a
  domain outcome, that logic needs to be in Application.
- No inline `.env` parsing, YAML loading, or custom config extraction — use
  `Microsoft.Extensions.Configuration` providers.
- No `catch (Exception)` around a mediator dispatch to return 500 with `ex.Message` — that
  leaks internals. Let the global exception middleware shape the response.

## Result & Maybe Contract

Controllers translate `Result<T>` and `Maybe<T>` from Application into HTTP status codes:

- `Result.Success(value)` → `Ok(value)` or `CreatedAtAction(...)`.
- `Result.Failure(error)` → `BadRequest`, `Conflict`, or `UnprocessableEntity` with the error
  string in the body.
- `Maybe<T>.None` → `NotFound()`.
- Use `.Match(ok => Ok(ok), err => BadRequest(err))` (or a `ToActionResult()` extension).
  Never `.Value` on an un-checked `Result`; never `?? throw` on a `Maybe`.

## Observability Contract

- Every controller action logs at `Information` on entry with the route template and safe route
  values (IDs yes, secrets no), using structured placeholders.
- Failed mediator dispatches log at `Warning` with the command name and failure reason.
- Unhandled exceptions are caught by a **single global exception handler middleware** that logs
  at `Error` and returns a sanitized response carrying a trace identifier only.
- Every SignalR `SendAsync` includes the correlation ID (`projectId`, `runId`, `taskId`) in
  the payload. No anonymous pushes.
- Every background service logs lifecycle events (`Started`, `TickCompleted`, `Stopped`) at
  `Information` so operators can confirm it's alive.

## Naming Rules

- **Controllers:** `{Resource}Controller`, resource in plural form — `TasksController`,
  `RunsController`, `ProjectsController`. Route attribute `[Route("api/{resource}")]`.
- **Controller actions** are verbs or HTTP-idiomatic names: `List`, `Get`, `Create`, `Cancel`,
  `ApproveGate`. Never `HandleX`, `ProcessY`, `DoZ`.
- **Hubs:** `{Scope}Hub` — `RunHub`, `ProjectHub`. Hub method names match the client-visible RPC.
- **Notifier adapters:** `SignalR{Port}` — `SignalRPhaseChangeNotifier`. The class name names
  the transport; the port names the capability.
- **Background services:** `{Capability}Service` — `EventProcessorService`, `SchedulerService`,
  `MonitorService`. Ends in `Service`; inherits `BackgroundService`.

## Testing Rules

- Controllers are tested end-to-end via `WebApplicationFactory<Program>` in
  `tests/FactoryOrchestrator.Tests.Integration/Controllers/`. No mocked mediators.
- Hubs are tested via the SignalR test host.
- Background services: extract the tick logic into a named method and unit-test that method.
  Don't test the `ExecuteAsync` loop.
- No controller is considered complete without a happy-path integration test and at least one
  failure-mode test (NotFound / BadRequest).

## Architectural Rules

| ID              | Rule |
|-----------------|------|
| `ORCH-API-R001` | Api's `ProjectReference` set is exactly `{Core, Application, Infrastructure}`. |
| `ORCH-API-R002` | Api's `PackageReference` set contains only `Mediator.Abstractions`, `Mediator.SourceGenerator`, `Microsoft.AspNetCore.*`, and ASP.NET-ecosystem packages. No Dapper, Npgsql, Temporalio, StackExchange.Redis, or YamlDotNet. |
| `ORCH-API-R003` | Controllers inject only `IMediator` and Application-defined ports. No `IXxxRepository` from Core, no `ITaskRunStarter`, no Infrastructure concrete types. |
| `ORCH-API-R004` | Controller action methods perform at most: bind route/body, dispatch via `IMediator`, translate `Result`/`Maybe` to `IActionResult`. No `for`/`foreach`, no branching on domain state, no direct I/O. |
| `ORCH-API-R005` | Controllers never `throw` for domain failures. `Result.Failure` becomes `BadRequest`/`Conflict`/`UnprocessableEntity`; `Maybe.None` becomes `NotFound`. |
| `ORCH-API-R006` | Hub method bodies contain only group management calls (`AddToGroupAsync`, `RemoveFromGroupAsync`) and authorization checks. No repository or mediator calls. |
| `ORCH-API-R007` | Background services own no domain decisions. They subscribe to an event source and either dispatch a `Command` via `IMediator` or invoke an Application-defined notifier port. |
| `ORCH-API-R008` | Controller and hub files stay ≤ 200 lines. Background service files stay ≤ 150 lines. Exceeding is a signal the layer has absorbed domain logic. |
| `ORCH-API-R009` | No `catch (Exception)` in a controller action that returns a 500 with `ex.Message`. A global exception handler middleware owns the unhandled-failure response. |
| `ORCH-API-R010` | SignalR notifiers implement Application-defined ports (e.g. `ITaskStatusNotifier`). Hub types are never referenced outside the Api project. |
| `ORCH-API-R011` | Environment/secret loading uses `Microsoft.Extensions.Configuration` providers. No inline `.env`, YAML, or ad-hoc file parsing in `Program.cs`. |
| `ORCH-API-R012` | Every controller action logs at `Information` on entry (route + safe params) and at `Warning`/`Error` on failure, using structured placeholders only. |
| `ORCH-API-R013` | Every SignalR `SendAsync` carries a correlation ID (projectId/runId/taskId) in the payload. |
| `ORCH-API-R014` | DI registration lives in `Program.cs` or in `ServiceCollectionExtensions` inside the Api project. No Infrastructure-owned extension method called from `Program.cs` that reaches beyond its own adapters. |

## Example — Good

`Services/SignalRPhaseChangeNotifier.cs` is the target shape: 22 lines, one port implementation
(`ITaskStatusNotifier`), one call to `hub.Clients.Group(...).SendAsync(...)` with a
correlation-ID-bearing payload, no branching. The class name declares the transport; the port
name declares the capability.
