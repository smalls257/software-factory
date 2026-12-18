# Agents — AGENTS.md

See root `CLAUDE.md` for global principles. This file covers rules specific to the agent
runtime layer.

## Purpose

The agents layer is the **Buffer between lifecycle execution and PI subprocesses**. It
translates agent dispatch requests (role, project context, message) into PI invocations
with full MCP tool access, then parses structured output back. This layer owns subprocess
management, MCP server configuration, recipe rendering, and output parsing. It does not
decide which agents to run or when — that's the lifecycle graph's job via the
`run_agents` catalog node.

## Principles at this Scale

- **Anchor** — `agent_runner.py` is named for its capability: it runs agents. Helper
  functions name the step: `build_project_context`, `render_system_prompt`, `invoke_pi`,
  `parse_agent_output`.
- **Shield** — Adding a new agent role = adding a new recipe YAML. No changes to
  `agent_runner.py` unless the new role needs a new MCP server or template variable.
- **Filter** — Callers (the `run_agents` catalog node) see: give role + context, get
  structured JSON back. PI subprocess framing, MCP config staging, JSONL parsing — all
  absorbed here.
- **Buffer** — This layer IS the subprocess boundary. No pipeline node or catalog node
  shells out to PI directly. All PI invocation routes through `agent_runner.py`.
- **Sensor** — Every agent dispatch logs: role, project_id, timeout, PI exit code. Output
  parsing logs warnings for malformed responses. Never silent on failure.
- **Engine** — PI subprocess is the expensive path. Minimize overhead: stage MCP config
  once, reuse temp dirs for agent groups, clean up reliably.

## What Belongs Here

- `agent_runner.py` — PI invocation, recipe rendering, output parsing.
- `orchestrator_client.py` — HTTP client for orchestrator API (project context, tasks,
  Workbench Copilot conversation history).
- Future: agent group orchestration (parallel dispatch, output merging).

## What Does Not Belong Here

- Agent role definitions — those are YAML recipes in `factory/recipes/`.
- MCP server implementations — those live in `factory/mcp_servers/`.
- Dispatch decisions — which agents run, in what order, with what gate conditions. That
  belongs in lifecycle definitions.
- Direct LLM calls that bypass PI — agents get full PI + MCP capability. No shortcuts.

## Subprocess Contract

All PI invocations go through `invoke_pi()`:

- Staged MCP config in temp HOME dir
- `--mode rpc --no-session` for non-interactive execution
- `--system-prompt` from rendered recipe
- Stdin JSONL for model selection + prompt
- Bounded by `timeout` parameter
- Temp dir cleaned up in `finally` block

No other code in the codebase may spawn a PI subprocess. This is the single entry point.

## Architectural Rules

| ID               | Rule |
|------------------|------|
| `AGENT-R001`     | All PI subprocess invocation goes through `invoke_pi()`. No inline `subprocess.run` with PI commands anywhere else. |
| `AGENT-R002`     | No `shell=True` in subprocess construction. Commands are `list[str]`. |
| `AGENT-R003`     | Temp directories cleaned up in `finally` blocks. No orphaned MCP configs on disk. |
| `AGENT-R004`     | `ROLE_MODULES` dict is the single source of truth for role → MCP server mappings. |
| `AGENT-R005`     | Output parsing never raises. Malformed output → logged warning + fallback response dict. |
| `AGENT-R006`     | Correlation IDs (`project_id`, `conversation_id`, `role`) on every INFO/ERROR log line. |
| `AGENT-R007`     | No secrets in log output. PI stderr may contain secrets; truncate before logging. |
| `AGENT-R008`     | Each file stays <= 200 lines. `agent_runner.py` is close to the limit — extract helpers into private modules if it grows. |

## Testing Rules

- `agent_runner.py` is tested via the `run_agents` catalog node tests.
- `invoke_pi()` is tested with a fake PI binary (shell script that echoes known JSONL).
- `parse_agent_output()` is unit-tested with known JSONL fixtures.
- `orchestrator_client.py` is tested via `httpx`-based request mocking (not `MagicMock`).
