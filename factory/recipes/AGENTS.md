# Recipes — AGENTS.md

See root `CLAUDE.md` for global principles. This file covers rules specific to agent
recipe definitions.

## Purpose

Recipes define **agent personas**. Each YAML file is a complete agent specification:
system prompt (with Jinja2 template slots), tool access, model preferences, and behavioral
constraints. Recipes are the "who" — they define how an agent thinks and acts. The "when"
and "where" are determined by lifecycle definitions and the `run_agents` catalog node.

## Principles at this Scale

- **Anchor** — The recipe name IS the agent's role. `qa-functional.yaml` defines what a
  functional QA agent does. The instructions section reads as a role description, not a
  code specification.
- **Shield** — Each recipe is standalone. Adding `end-user-casual.yaml` does not modify
  `qa-functional.yaml`. Recipes reference tools and MCP servers by name; they don't import code.
- **Filter** — Recipe instructions speak in domain language: "You are a QA tester. Your job
  is to find bugs." No implementation details about PI subprocess framing, JSONL parsing,
  or MCP protocol internals.
- **Buffer** — Recipes are pure configuration. They contain no executable code. Jinja2
  templates are rendered at dispatch time by `agent_runner.py`.
- **Sensor** — Each recipe defines its output contract — the structured JSON fields the
  agent must return. This contract is what gate evaluators check.
- **Engine** — Recipe complexity affects token usage. Keep instructions focused. A recipe
  that tries to make the agent do everything produces worse results than a focused one.

## Structure

```yaml
name: role-name
description: One-line summary
model: claude-sonnet-4-6        # optional, default from agent config
timeout_seconds: 1800           # optional, default 1800
mcp_servers:                    # optional, list of MCP server module paths
  - factory.mcp_servers.helper_tools
instructions: |
  Jinja2 template with:
  {{ project_context }}         # injected at render time
  {{ conversation_history }}    # injected at render time

  ## Your Role
  ...

  ## Output Contract
  Return JSON with these fields:
  ...
```

## What Belongs Here

- One YAML file per agent role.
- Files named `{role-name}.yaml` with kebab-case matching the role name used in
  lifecycle definitions and run_agents params.
- Role families: `coder-*.yaml`, `test-writer-*.yaml`, `qa-*.yaml`, `end-user-*.yaml`.

## What Does Not Belong Here

- Executable code — recipes are data. Logic lives in `agent_runner.py` or MCP servers.
- MCP server implementations — those live in `factory/mcp_servers/`.
- Lifecycle definitions — recipes are referenced by name from `run_agents` catalog
  node params.
- Hardcoded project-specific context — recipes are reusable across projects. Project
  context is injected via Jinja2 template variables.

## Output Contract

Every recipe MUST define its output contract in the instructions section. This is not
optional — gate evaluators depend on specific JSON fields.

| Agent Type | Required Output Fields |
|------------|----------------------|
| QA agents | `critical_count`, `findings` or `tests_passed`/`tests_failed` |
| End-user agents | `session_report`, `friction_points` or `bugs_found` |

The output contract is enforced by prompt instruction. The `run_agents` catalog node
validates the output shape and logs warnings for malformed responses.

## Architectural Rules

| ID               | Rule |
|------------------|------|
| `RECIPE-R001`    | One recipe per file. File name matches role name (kebab-case). |
| `RECIPE-R002`    | Instructions section defines the output contract explicitly. No implicit output shapes. |
| `RECIPE-R003`    | No executable code in YAML. Jinja2 templates for variable injection only. |
| `RECIPE-R004`    | MCP servers referenced by module path only. Recipe does not configure server internals. |
| `RECIPE-R005`    | Instructions speak in domain language. No references to PI internals, JSONL framing, subprocess mechanics, or MCP protocol details. |
| `RECIPE-R006`    | Recipe instructions stay under 2000 tokens. Longer instructions degrade agent performance. Split complex roles into multiple focused agents. |
| `RECIPE-R007`    | Template variables limited to `{{ project_context }}` and `{{ conversation_history }}`. Custom variables require updating `agent_runner.py` render logic — coordinate explicitly. |

## Testing Rules

- Recipe YAML is validated at publish time by `agent_runner.py` (loads, renders, checks
  required fields).
- Output contract compliance is tested via integration tests: dispatch agent with known
  input, assert output contains required fields.
- No unit tests for YAML content — test the rendered system prompt via agent dispatch tests.
