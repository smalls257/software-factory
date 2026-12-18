# Mcp Layer — AGENTS.md

See root `CLAUDE.md` for global principles. This file covers rules specific to the Mcp layer.

## Purpose

The Mcp server is a **secondary inbound edge**: an MCP stdio host that exposes orchestrator
capabilities to external model clients (Claude Desktop, Cline, etc.) as tools. It is a peer
of Api, not a layer above or below it — both translate external protocols into orchestrator
commands. Mcp's only job is to map tool invocations to HTTP calls against the Api.

## Principles at this Scale

- **Anchor** — Tool names and descriptions are the external contract — they name a capability
  (`CreateTask`, `CancelRun`), never an implementation detail.
- **Shield** — The Api can change its routes without touching tool classes, and Infrastructure
  can be re-platformed without affecting tools, because this layer talks HTTP only.
- **Filter** — MCP transport shapes (`Tool`, `Content`, `JsonDocument`) stop at the tool
  boundary; nothing upstream or adjacent imports `ModelContextProtocol.*` types.
- **Buffer** — Mcp shields the Api from MCP protocol churn. Api shields Application from HTTP.
- **Sensor** — Every tool invocation is logged at `Information` with the tool name and safe
  arguments (IDs yes, free-text descriptions yes, secrets no).
- **Engine** — Tool bodies do one HTTP round trip; no client-side aggregation, retries, or
  fan-out. If a capability needs orchestration, build it in Application and expose one HTTP
  endpoint.

## What Belongs Here

- **Tool classes** in `Tools/` — `[McpServerToolType]` sealed classes, one per resource
  (`TaskTools`, `RunTools`). Methods are static, decorated with
  `[McpServerTool]` + `[Description(...)]`.
- **Transport clients** in `Services/` — one client per external system (`OrchestratorApiClient`
  talks to the orchestrator Api). Each has an interface in the same file.
- **Options types** in `Services/` — `OrchestratorApiOptions`,
  bound via `IOptions<T>`.
- **`Program.cs`** — composition root: configuration binding, DI, `AddMcpServer`,
  `.WithTools<T>()` registration, stderr-only logging.

## What Does Not Belong Here

- No domain logic. If a tool needs to decide between outcomes, the decision belongs behind an
  Api endpoint, not in the tool body.
- No direct Infrastructure access — no Dapper, no Npgsql, no Redis. The only
  technology Mcp speaks is HTTP.
- No `global using` re-exports from other projects. Each `using` is explicit at the file level.
- No writes to `stdout` outside the MCP protocol itself. `stdout` is the MCP channel; all logs
  go to `stderr`.
- No tool classes or methods that know about the Api's URL structure beyond one constant in
  the transport client.

## Result & Maybe Contract

Mcp is an outbound HTTP client of the Api, so it inherits the Api's contract over JSON:

- Tool method return types are `string` (the MCP host renders strings as tool output). The
  body is the raw JSON from the Api passed through via `doc.RootElement.GetRawText()`, or a
  human-readable message when the Api returns 404 / the operation returned `false`.
- Transport-client methods that may legitimately return no result (e.g., `GetTaskAsync(id)`
  when the id is unknown) return `JsonDocument?` and translate HTTP 404 to `null`. Other HTTP
  failures propagate via `EnsureSuccessStatusCode()`.
- No tool method catches `HttpRequestException` to produce a "friendly" string. Let it
  propagate; the MCP host surfaces it as a tool error.

## Observability Contract

- `Program.cs` configures `LogToStandardErrorThreshold` so all `ILogger` output lands on
  `stderr`. Any change that lets logs touch `stdout` breaks the MCP client.
- Every tool method logs at `Information` on entry with the tool name and the arguments that
  are safe to log. Log at `Warning` when the Api returns a non-success status (before the
  exception propagates).
- Transport clients log at `Debug` on entry with the HTTP method and route template, and at
  `Error` on non-success responses before throwing.
- Correlation IDs: when a tool receives a `taskId`, `runId`, or `projectId`, it is logged as
  a structured placeholder (`{TaskId}`) and included in every downstream HTTP call.

## Naming Rules

- **Tool classes:** `{Resource}Tools` — `TaskTools`, `RunTools`. One class
  per top-level resource exposed to MCP clients.
- **Tool methods:** verbs in domain language — `ListTasks`, `GetTask`, `CreateTask`,
  `CancelTask`, `ApproveGate`. Never `HandleX`, `ProcessY`, `DoZ`.
- **Transport clients:** `{System}Client` paired with `I{System}Client` — `OrchestratorApiClient`
  / `IOrchestratorApiClient`. The `Client` suffix signals "outbound HTTP".
- **Options types:** `{System}Options` — `OrchestratorApiOptions`. Section names match:
  `Configuration.GetSection("Orchestrator")`.

## Testing Rules

- Tool classes are unit-tested with a fake `I{System}Client` that returns real-shaped
  `JsonDocument`s. Each test asserts the tool translates arguments correctly and returns the
  expected string shape.
- Transport clients are integration-tested with `WebApplicationFactory<Program>` hosting the
  real Api and a `HttpClient` bound to its test server. Exercise happy path, 404, and
  5xx-propagation per method.
- No end-to-end MCP stdio test is required in this repo; rely on the MCP host's own tool
  invocation flow for protocol coverage.

## Architectural Rules

| ID              | Rule |
|-----------------|------|
| `ORCH-MCP-R001` | (prose — `.csproj` XML not scanned by Semgrep) Mcp's `ProjectReference` set is exactly `{FactoryOrchestrator.Core}`. No reference to Application, Infrastructure, or Api. |
| `ORCH-MCP-R002` | Mcp's `PackageReference` set is limited to `Microsoft.Extensions.Hosting`, `Microsoft.Extensions.Http`, `Microsoft.Extensions.Options`, and `ModelContextProtocol`. No Dapper, Npgsql, Temporalio, StackExchange.Redis, or MediatR. |
| `ORCH-MCP-R003` | No file in Mcp uses `global using` to re-export types from another project. Every `using` is explicit at the file level. |
| `ORCH-MCP-R004` | Tool classes are `sealed` and annotated `[McpServerToolType]`. Tool methods are `public static`, annotated `[McpServerTool]`, and carry a `[Description]` attribute describing the capability in domain language. |
| `ORCH-MCP-R005` | Every tool parameter carries a `[Description]` attribute. Parameter descriptions name the business concept (`"GitHub repo in owner/name format"`), not the storage type. |
| `ORCH-MCP-R006` | Tool method bodies perform at most: translate parameters, call one transport-client method, return its payload or a short message. No branching on domain state, no second HTTP call, no loops. |
| `ORCH-MCP-R007` | Transport clients expose an interface in the same file. The class is injected as the interface; tool methods depend only on the interface. |
| `ORCH-MCP-R008` | All logging is configured to emit on `stderr` via `LogToStandardErrorThreshold`. No call in Mcp writes to `Console.Out` directly. |
| `ORCH-MCP-R009` | No Mcp file imports `Dapper`, `Npgsql`, `Temporalio`, `StackExchange.Redis`, `FactoryOrchestrator.Infrastructure.*`, or `FactoryOrchestrator.Application.*`. |
| `ORCH-MCP-R010` | Tool files stay ≤ 150 lines. Transport-client files stay ≤ 200 lines. Exceeding is a signal to split by resource. |
| `ORCH-MCP-R011` | Options types are bound via `builder.Services.Configure<T>(section)` and consumed via `IOptions<T>`. No direct `IConfiguration` access inside tool or client code. |

## Example — Good

`Tools/TaskTools.cs` is close to the target shape: 50 lines, four static tool methods, each
one translates arguments → calls `IOrchestratorApiClient` → returns the JSON string. No
branching on domain state, no local storage, no logging of secrets.
