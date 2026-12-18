# Core Layer — AGENTS.md

See root `CLAUDE.md` for global principles. This file covers rules specific to the Core layer.

## Purpose

Core is the **Anchor**. Every business concept — what a Task is, what a Run is, what events the
system emits — lives here in its purest form. Nothing about *how* we store, transport, or serve
those concepts belongs in this project.

## Principles at this Scale

- **Anchor** — Core is where intent lives; models and events *are* the business vocabulary.
- **Shield** — Core has no dependencies, so it cannot be destabilized by anything below it.
- **Filter** — Interface method names tell the domain story; no implementation verbs leak.
- **Buffer** — Core passes the Airplane Test by construction: no network, no database, no framework.
- **Sensor** — Event types, streams, and payload shapes live here. Observability starts with a
  well-named `FactoryEvent` constant; if you can't name what happened, you can't watch for it.
- **Engine** — Core types are structs/records where reasonable; no hidden allocations, no reflection.

## What Belongs Here

- **Domain models** in `Models/` — POCOs / records describing business entities (`Run`, `FactoryTask`,
  `Project`, `Conversation`). Data and intent only.
- **Port interfaces** in `Interfaces/` — the contracts the rest of the system speaks through
  (`IRunRepository`, `IEventBus`, `ITaskRunStarter`). Capability-named, not implementation-named.
- **Events** in `Events/` — past-tense business facts (`FactoryEvent`, `EventTypes`, `Streams`).

## What Does Not Belong Here

- No persistence concerns — no Dapper attributes, EF annotations, connection strings, SQL.
- No transport concerns — no HTTP, gRPC, Redis, SignalR.
- No logging, DI wiring, ASP.NET attributes, or MediatR-style infrastructure types.
- No decision-making logic — Core types are inert. Decisions live in Application. One named
  exception: pure, I/O-free decision logic that Infrastructure adapters share with Application
  lives here because Infrastructure cannot reference Application — e.g.
  `Loops/Plugs/*Terminator`, `Attachments/FiringDecider`, `Attachments/BindingValidator`. It stays
  pure so the rules are tested without a server; anything needing I/O or orchestration still
  belongs in Application.
- No `throw` inside model code — models hold data; validation happens where data enters the system.

## Naming Rules

- **Models** are business nouns, singular: `Run`, `FactoryTask`, `AttentionItem`. Never `TaskDto`,
  `TaskEntity`, `TaskModel` — the namespace already says `Models`.
- **Interfaces** start with `I` and name the *capability*: `ITaskRunStarter`, not `IPostgresClient`.
- **Interface methods** are verbs in domain language, async-suffixed: `ApproveGateAsync`,
  `CancelAsync`, `FindByPrUrlAsync`. Never `HandleX`, `ProcessY`, `DoZ`.
- **Event types** are past-tense: `run.started`, `pr.merged`, `phase.changed`.
- **One capability per interface.** If an interface has more than ~7 methods, it's almost
  certainly two or more capabilities pretending to be one (see `ORCH-CORE-R004`).

## Testing Rules

Core has no tests of its own — it has no behavior to test. Interface contracts are exercised by:

- **Application tests** prove handlers use the interface correctly (with a fake implementation).
- **Infrastructure integration tests** prove the real adapter satisfies the contract.

If you feel the urge to unit-test a Core type, behavior has grown where it shouldn't be. Move it
to Application and test it there.

## Architectural Rules

Stable IDs for machine enforcement. Annotate test assertions with the rule ID they cover.

| ID              | Rule |
|-----------------|------|
| `ORCH-CORE-R001` | (prose — `.csproj` XML not scanned by Semgrep) The Core project has zero `ProjectReference` entries. |
| `ORCH-CORE-R002` | Core's only permitted third-party `PackageReference` is `CSharpFunctionalExtensions`. Nothing else — BCL plus CSFE. |
| `ORCH-CORE-R003` | No type in Core has a `using` for `Dapper`, `Temporalio`, `StackExchange.Redis`, `Microsoft.AspNetCore.*`, `MediatR`, `Microsoft.Extensions.DependencyInjection`, `Microsoft.Extensions.Logging`, `Npgsql`, or any HTTP client namespace. |
| `ORCH-CORE-R004` | Every interface in `Interfaces/` declares ≤ 7 public methods. Capability-scoped ports only. |
| `ORCH-CORE-R005` | Every interface name starts with `I` followed by a capability noun (not an implementation or technology name). |
| `ORCH-CORE-R006` | Every `Task`- or `Task<T>`-returning interface method name ends in `Async`. |
| `ORCH-CORE-R007` | No type under `Models/` declares a method body beyond property accessors — models are inert data. |
| `ORCH-CORE-R008` | No `throw` statement appears in any file under `Models/` or `Events/`. |
| `ORCH-CORE-R009` | `EventTypes` constant *values* are dotted, lower-case, past-tense strings (e.g. `run.started`). |
| `ORCH-CORE-R010` | No Core type carries a serialization attribute tied to a specific framework (e.g. `[Column]`, `[Table]`, `[JsonPropertyName]` is allowed only on records in `Events/` that cross the wire). |
| `ORCH-CORE-R011` | Interface methods that may legitimately return no result use `Maybe<T>`, not `T?` or `Nullable<T>`. |
| `ORCH-CORE-R012` | Interface methods with named failure modes return `Result<T>` or `Result<T, TError>` where `TError` is a domain-named type in Core. Programmer errors still throw. |
| `ORCH-CORE-R013` | Every event emitted by the system has a matching constant in `Events/EventTypes` and, when the payload is structured, a record type in `Events/`. No ad-hoc anonymous payloads. |

## Example — Good

`Models/Run.cs` is the target shape: a 38-line POCO with explicit fields, including rewind
provenance (`RewoundFromRunId`, `RewindToSha`, `StartNode`) that preserves intent without
describing mechanism. It reads as a record of what a Run *is*, not how we track it.
