# Orchestrator — AGENTS.md

See root `CLAUDE.md` for global principles. This file covers orchestrator-specific rules.

## Stack

C# / .NET 9. Five projects: `Core`, `Application`, `Infrastructure`, `Api`, `Mcp`.
Each has its own `AGENTS.md` with layer-specific rules.

## Static Analysis Gate

**Semgrep runs before every `dotnet build`** via `Directory.Build.targets`. Rules are in
`.semgrep/orchestrator/` at the repo root, one file per layer:

| Rule file | Layer enforced |
|---|---|
| `core.yaml` | Core — no infrastructure imports, no EF/Npgsql/HTTP |
| `application.yaml` | Application — no direct DB access, no infrastructure types |
| `infrastructure.yaml` | Infrastructure — no domain logic, EF confined here |
| `api.yaml` | Api — thin controllers only, no business logic |
| `mcp.yaml` | Mcp — no direct DB or HTTP calls |
| `no-temporal.yaml` | All orchestrator projects — `ORCH-NO-TEMPORAL-R001` bans `Temporalio` imports |

**Rules:**
- Do not suppress Semgrep findings — fix the violation
- Do not use `SKIP_SEMGREP=1` to make a build pass; it exists for genuine tooling failures only
- When adding a rule, verify it fires correctly before merging: `semgrep scan --config .semgrep/orchestrator/ orchestrator/src/ --error`

## Layer Dependency Order

```
Core  ←  Application  ←  Infrastructure
                      ←  Api
                      ←  Mcp
```

Nothing flows upward. Core has zero project references. Infrastructure, Api, and Mcp each
reference Application and Core only.

## Deployables (PH7 carve)

The orchestrator ships as TWO processes sharing Core/Infrastructure/Application:
- `FactoryOrchestrator.Api` — HTTP surface (control-plane, conversation, terminal),
  SignalR hubs, EventBridge, trigger services.
- `FactoryOrchestrator.Scheduler` — the scheduler + Redis event-consumer, own process
  lifecycle. Restarting the API does NOT bounce it (ends the shared-fate hazard). It only
  publishes to SignalR (no MapHub); its ProjectHub pushes reach browsers on the API host
  via a SignalR Redis backplane configured on both hosts.

Boundary (Shield / directed): control-plane-core must not depend on conversation or IDE;
the two products must not depend on each other; conversation MAY depend on control-plane-core.
Guarded by NetArchTest (`Architecture/SurfaceBoundaryTests.cs`: ORCH-CARVE-R001/R002 +
ORCH-SCHED-R002 host guard) and semgrep (`.semgrep/orchestrator/surface-boundary.yaml`;
`ORCH-SCHED-R001` `.csproj` project-reference direction is recorded in prose since Semgrep does not scan `.csproj`). Full per-surface assembly/process split is deferred (DG-2a);
the guards make it mechanical.
