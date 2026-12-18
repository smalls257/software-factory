# Tests Layer — AGENTS.md

See root `CLAUDE.md` for global principles. This file covers rules specific to the
orchestrator test suite.

## Purpose

Tests prove the architectural contracts hold. The split isn't bureaucratic — each suite asks
a different question:

- **Unit** — "Does this handler compose Core ports correctly?" Pure, fast, no containers.
- **Integration** — "Does the real adapter satisfy the Core port contract?" Real Postgres,
  real HTTP host.

## Principles at this Scale

- **Anchor** — Test names describe the business outcome (`ApprovePhase_AdvancesFromIntakeToArchitecture`),
  not the method call (`ApproveAsync_Succeeds`).
- **Shield** — Unit tests never reach Infrastructure. Integration tests never stub out the
  technology they're validating. Changing Redis or Dapper should ripple into exactly one
  suite.
- **Filter** — Stubs return real-shaped data. Mocks that assert call counts are a smell; they
  test how the handler talks to itself rather than what it did.
- **Buffer** — Testcontainers (`Testcontainers.PostgreSql`) absorb the "how do we get a
  database" question; tests depend on the port, not the container lifecycle.
- **Sensor** — A failing architectural rule must fail a test. The rule tables in the layer
  `AGENTS.md` files are the machine-checkable contract.
- **Engine** — The unit suite runs in seconds; the integration suite in minutes.

## Project Layout

| Project                                  | Purpose                                                               |
|------------------------------------------|-----------------------------------------------------------------------|
| `FactoryOrchestrator.Tests.Unit`         | Handler + service tests against Core interfaces faked with NSubstitute. |
| `FactoryOrchestrator.Tests.Integration`  | End-to-end via `WebApplicationFactory<Program>` with Testcontainers.  |

There is **one** test project per purpose. No additional top-level project named
`FactoryOrchestrator.Tests` (the bare name) should exist.

## What Belongs in Each

### Unit (`tests/FactoryOrchestrator.Tests.Unit`)

- One file per handler, named `{Handler}Tests.cs`, located in
  `{Aggregate}/{Handler}Tests.cs` matching the Application layout.
- Dependencies are Core interfaces faked with `Substitute.For<IXxxRepository>()`. Substitutes
  return real-shaped domain records, never `null` when the port declares `Maybe<T>`.
- Every handler gets: one happy-path test, one `Result.Failure` test, and — when the handler
  is observability-sensitive — one assertion that the logged decision carried the expected
  correlation ID.
- Architectural unit tests (when added) live here in `Architecture/{Layer}Tests.cs` and assert
  the rule table from the corresponding `AGENTS.md` — e.g. "no type in Application imports
  Dapper" (rule `ORCH-APP-R002`). Annotate each `[Fact]` with the rule ID it covers.

### Integration (`tests/FactoryOrchestrator.Tests.Integration`)

- One file per inbound surface (controller, hub, background service) or per adapter
  (`{Adapter}Tests.cs`) depending on what's being exercised.
- Hosts the Api via `WebApplicationFactory<Program>`; hosts Postgres via
  `Testcontainers.PostgreSql`. Redis uses a container or test server when exercised.
- Assertions target the external contract: HTTP status codes, SignalR messages received,
  stream entries observed on `IEventBus`. No `Substitute.For<IRepository>()` in this suite —
  the point is to run the real adapter.
- `Fakes/` holds test-only doubles for external systems we do not containerize (GitHub API,
  context-service Pin/Loop HTTP). Every fake here implements a Core or Application port.

## What Does Not Belong in Any Suite

- No direct SQL from a unit test. If you need a database, you're writing an integration test.
- No `Thread.Sleep` in a unit test. Use `TaskCompletionSource`, awaited signals, or rewrite
  the handler to surface the completion.
- No "smoke test" that just calls a method and asserts non-exception. Tests that would pass
  regardless of behavior are Paper Tigers.
- No fakes that return different shapes for the same input across tests. A substitute that
  mutates its own contract between `[Fact]`s hides logic.
- No `catch` blocks inside tests. If the code throws, the test should fail with the real stack.

## Naming Rules

- **Test classes:** `{Sut}Tests` — `ApproveGateHandlerTests`, `TasksControllerTests`.
- **Test methods:** `{Method}_{Condition}_{Outcome}` or just `{Condition}_{Outcome}` —
  `Handle_ThrowsKeyNotFound_WhenRunDoesNotExist`, `ApprovePhase_AdvancesFromIntakeToArchitecture`.
  Names describe the business outcome; never `Test1`, `ItWorks`.
- **Fixtures:** `{Scope}Fixture` — `OrchestratorFixture`, `PostgresFixture`. Fixtures
  wire containers and clients; individual tests read the fixture, never bootstrap their own.
- **Fake classes:** `Fake{Port}` — `FakeTaskRunStarter`, `FakeGitHubPrService`.

## Testing Rules

| ID              | Rule |
|-----------------|------|
| `ORCH-TEST-R001` | Unit tests reference only `FactoryOrchestrator.Core`, `FactoryOrchestrator.Application`, `FactoryOrchestrator.Infrastructure`, `Mediator.Abstractions`, `NSubstitute`, and xUnit. No `Microsoft.AspNetCore.Mvc.Testing`, no `Testcontainers.*`. |
| `ORCH-TEST-R002` | No unit test opens an `NpgsqlConnection` or issues a live HTTP request. Use Core port fakes. |
| `ORCH-TEST-R003` | Integration tests reference only `FactoryOrchestrator.Api` (transitively pulling the rest). No test takes a direct `ProjectReference` to Infrastructure to reach private types. |
| `ORCH-TEST-R004` | Integration tests use `Testcontainers.PostgreSql` (or equivalent fixture) for Postgres, and SignalR / HTTP via `WebApplicationFactory<Program>`. No mocked mediator, no mocked repository. |
| `ORCH-TEST-R005` | Every handler defined in Application has at least one corresponding `{Handler}Tests.cs` in `FactoryOrchestrator.Tests.Unit/{Aggregate}/`. |
| `ORCH-TEST-R006` | Every controller action has at least one integration test covering the happy path and one covering a mapped failure (NotFound / BadRequest / Conflict). |
| `ORCH-TEST-R007` | Every Core port implemented in Infrastructure has at least one integration test that exercises the port contract against the real technology. |
| `ORCH-TEST-R008` | Temporary characterization snapshots are retired once replaced by Unit/Integration coverage; no `FactoryOrchestrator.Tests.Characterization` project remains in the solution. |
| `ORCH-TEST-R009` | Architectural tests (when present) live in `FactoryOrchestrator.Tests.Unit/Architecture/` and each `[Fact]` is annotated in XML doc-comment with the rule ID(s) it enforces. |
| `ORCH-TEST-R010` | Test method names describe the outcome in domain terms (`ApprovePhase_AdvancesFromIntakeToArchitecture`). No `Test1`, `ItWorks`, or `HandlesEdgeCase`. |
| `ORCH-TEST-R011` | Fakes return real-shaped data; they never assert call counts. If a test needs to verify a port was invoked with specific arguments, use `Received(1).Method(Arg.Is<T>(...))` exactly once, not as the primary assertion. |
| `ORCH-TEST-R012` | (prose) No `Thread.Sleep` or fixed delays in unit tests. In integration tests, use bounded `Task.Delay` only when awaiting an externally observable side-effect, with a timeout and an explanatory comment. |
| `ORCH-TEST-R013` | Only one top-level test project per purpose (`Unit` or `Integration`). The bare `FactoryOrchestrator.Tests` project must not exist. |

## Example — Good

`FactoryOrchestrator.Tests.Unit/Runs/ApproveGateHandlerTests.cs` is close to the target shape
for Unit: NSubstitute fakes of Core ports, one happy-path + multiple guard tests, no HTTP or
database. Once migrated to CSFE, the `Throws<KeyNotFoundException>` assertions become
`Result.Failure` assertions matching the Application rule `ORCH-APP-R011`.
