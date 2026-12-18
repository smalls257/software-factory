"""Seed state fields, MCP servers and tools.

Called on every startup. Idempotent — skips entries that already exist. Actions
are seeded from versioned manifests by seed_actions.py.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .implementations.catalog_repository import CatalogNodeRepository
    from .implementations.state_field_repository import StateFieldRepository
    from .implementations.tool_repository import ToolRepository
    from .implementations.mcp_server_repository import McpServerRepository

from .models import FieldType, McpServer, StateFieldDef, ToolDef

logger = logging.getLogger(__name__)

SEED_STATE_FIELDS: list[dict] = [
    {"name": "task", "field_type": FieldType.STRING, "description": "Task title or description from the orchestrator"},
    {"name": "repo", "field_type": FieldType.STRING, "description": "GitHub repository in owner/repo format"},
    {"name": "workspace", "field_type": FieldType.STRING, "description": "Absolute path to the cloned workspace directory"},
    {"name": "branch", "field_type": FieldType.STRING, "description": "Git branch name for this run"},
    {"name": "error", "field_type": FieldType.STRING, "description": "Error message from the most recent node failure. Null on success."},
    {"name": "attempt", "field_type": FieldType.NUMBER, "description": "Current retry attempt number. Starts at 1."},
    {"name": "gate_passed", "field_type": FieldType.BOOLEAN, "description": "Whether the gate node's build/lint/test checks all passed"},
    {"name": "gate_checks", "field_type": FieldType.ARRAY, "description": "Individual check results from the gate node"},
    {"name": "quality_passed", "field_type": FieldType.BOOLEAN, "description": "Whether static analysis passed policy thresholds"},
    {"name": "quality_feedback", "field_type": FieldType.OBJECT, "description": "Structured feedback from the quality evaluator"},
    {"name": "review_passed", "field_type": FieldType.BOOLEAN, "description": "Whether the PR review found no blocking issues"},
    {"name": "review_findings", "field_type": FieldType.STRING, "description": "Markdown summary of review findings"},
    {"name": "review_summary", "field_type": FieldType.STRING, "description": "One-line verdict from the reviewer"},
    {"name": "agent_report", "field_type": FieldType.OBJECT, "description": "The last agent's structured report, as given to its submit tool"},
    {"name": "pr_url", "field_type": FieldType.STRING, "description": "URL of the created/updated pull request"},
    {"name": "pr_number", "field_type": FieldType.NUMBER, "description": "GitHub PR number"},
    {"name": "pr_classification", "field_type": FieldType.STRING, "description": "Risk classification: auto_merge or needs_review", "constraints": {"enum": ["auto_merge", "needs_review"]}},
    {"name": "pr_risk_score", "field_type": FieldType.NUMBER, "description": "Risk score from 0.0-1.0 based on lines changed and file types touched", "constraints": {"min": 0, "max": 1}},
    {"name": "pr_risk_reasons", "field_type": FieldType.ARRAY, "description": "List of human-readable reasons for the risk score"},
    {"name": "pr_merged", "field_type": FieldType.BOOLEAN, "description": "Whether the PR was successfully merged"},
    {"name": "pr_merge_method", "field_type": FieldType.STRING, "description": "How the PR was merged: auto or human"},
    {"name": "pr_outcome", "field_type": FieldType.STRING, "description": "Why a PR was left open instead of merged: awaiting required human review"},
    {"name": "last_commit_sha", "field_type": FieldType.STRING, "description": "SHA of the most recent commit made by an agent node"},
    {"name": "test_summary", "field_type": FieldType.STRING, "description": "Summary of test results from the gate node"},
    {"name": "feedback_reason", "field_type": FieldType.STRING, "description": "Human or evaluator feedback passed back to the coder on a feedback edge"},
    {"name": "feedback_iteration", "field_type": FieldType.NUMBER, "description": "Current feedback loop iteration", "constraints": {"min": 0}},
    {"name": "lines_changed", "field_type": FieldType.NUMBER, "description": "Total lines added + removed in the PR diff"},
    {"name": "start_ms", "field_type": FieldType.NUMBER, "description": "Unix epoch milliseconds when the run started"},
    {"name": "stack", "field_type": FieldType.STRING, "description": "Technology stack the checks run against, set by confirm_stack"},
    {"name": "check_outcome", "field_type": FieldType.STRING, "description": "Outcome of the most recent check_* action"},
    {"name": "check_report", "field_type": FieldType.OBJECT, "description": "Structured report from the most recent check_* action"},
    {"name": "rework_count", "field_type": FieldType.NUMBER, "description": "How many times request_rework has sent work back to the coder"},
    {"name": "rework_target", "field_type": FieldType.STRING, "description": "Which role request_rework sent the work to: code (the coder) or tests (the test writer)"},
]

SEED_MCP_SERVERS: list[dict] = [
    {"name": "output_tools", "transport": "stdio", "description": "Structured output tools for agent responses", "is_system": True},
    {"name": "orchestrator_tools", "transport": "stdio", "description": "Built-in workspace tools: git, GitHub API, file read/write, shell", "is_system": True},
]

SEED_TOOLS: list[dict] = [
    {"name": "git", "server": "orchestrator_tools", "description": "Execute git commands in the workspace repository", "permission_schema": {"allowed_operations": {"type": "array", "items": "string", "description": "Git operations this node can perform", "examples": ["clone", "commit", "push", "branch", "checkout", "diff"]}}},
    {"name": "github_api", "server": "orchestrator_tools", "description": "Interact with GitHub PRs, issues, reviews, and merges", "permission_schema": {"allowed_scopes": {"type": "array", "items": "string", "examples": ["pulls", "issues", "reviews", "merges"]}}},
    {"name": "file_read", "server": "orchestrator_tools", "description": "Read files in the workspace", "permission_schema": {"path_patterns": {"type": "array", "items": "string", "description": "Glob patterns for allowed read paths", "examples": ["**/*"]}}},
    {"name": "file_write", "server": "orchestrator_tools", "description": "Create or modify files in the workspace", "permission_schema": {"path_patterns": {"type": "array", "items": "string"}, "excluded_patterns": {"type": "array", "items": "string", "description": "Glob patterns for denied write paths", "examples": [".env", "*.key", "*.pem"]}}},
    {"name": "shell", "server": "orchestrator_tools", "description": "Execute shell commands in the workspace", "permission_schema": {"allowed_commands": {"type": "array", "items": "string", "description": "Whitelisted command prefixes"}, "blocked_commands": {"type": "array", "items": "string", "description": "Denied command patterns"}}},
    {
        "name": "submit_coder_report",
        "server": "output_tools",
        "description": "Structured output tool for the coder agent. Agent calls this when implementation is complete.",
        "input_schema": {
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["done", "cannot_proceed"]},
                "summary": {"type": "string", "maxLength": 500},
                "files_changed": {"type": "array", "items": {"type": "string"}},
                "blocker": {"type": ["string", "null"]},
            },
            "required": ["status", "summary"],
        },
    },
    {
        "name": "submit_test_report",
        "server": "output_tools",
        "description": "Structured output tool for the test writer agent. Agent calls this when tests are written.",
        "input_schema": {
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["done", "blocked"]},
                "summary": {"type": "string", "maxLength": 500},
                "files_changed": {"type": "array", "items": {"type": "string"}},
                "tests_added": {"type": "integer"},
                "blocker": {"type": ["string", "null"]},
            },
            "required": ["status", "summary"],
        },
    },
    {
        "name": "submit_review",
        "server": "output_tools",
        "description": "Structured output tool for the reviewer agent. Agent calls this with review verdict.",
        "input_schema": {
            "type": "object",
            "properties": {
                "verdict": {"type": "string", "enum": ["approve", "request_changes", "needs_info"]},
                "summary": {"type": "string", "maxLength": 500},
                "comments": {"type": "array", "items": {"type": "object", "properties": {"file": {"type": "string"}, "line": {"type": "integer"}, "message": {"type": "string"}}, "required": ["file", "line", "message"]}},
                "blocking_questions": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["verdict", "summary"],
        },
    },
]


async def seed_catalog(
    catalog_repo: CatalogNodeRepository,
    state_field_repo: StateFieldRepository | None = None,
    tool_repo: ToolRepository | None = None,
    mcp_server_repo: McpServerRepository | None = None,
) -> None:
    if state_field_repo:
        await _seed_state_fields(state_field_repo)
    server_id_map: dict[str, str] = {}
    if mcp_server_repo:
        server_id_map = await _seed_mcp_servers(mcp_server_repo)
    if tool_repo:
        await _seed_tools(tool_repo, server_id_map)


async def _seed_state_fields(repo: StateFieldRepository) -> None:
    for spec in SEED_STATE_FIELDS:
        existing = await repo.get_by_name(spec["name"])
        if existing:
            logger.info("State field '%s' already exists, skipping", spec["name"])
            continue
        field = StateFieldDef(**spec)
        await repo.create(field)
        logger.info("Seeded state field: %s", spec["name"])


async def _seed_mcp_servers(repo: McpServerRepository) -> dict[str, str]:
    id_map: dict[str, str] = {}
    for spec in SEED_MCP_SERVERS:
        existing = await repo.get_by_name(spec["name"])
        if existing:
            id_map[spec["name"]] = existing.id
            logger.info("MCP server '%s' already exists, skipping", spec["name"])
            continue
        server = McpServer(**spec)
        created = await repo.create(server)
        id_map[spec["name"]] = created.id
        logger.info("Seeded MCP server: %s", spec["name"])
    return id_map


async def _seed_tools(repo: ToolRepository, server_id_map: dict[str, str]) -> None:
    for spec in SEED_TOOLS:
        existing = await repo.get_by_name(spec["name"])
        if existing:
            logger.info("Tool '%s' already exists, skipping", spec["name"])
            continue
        server_name = spec.get("server", "")
        tool = ToolDef(
            name=spec["name"],
            description=spec.get("description", ""),
            server_id=server_id_map.get(server_name, ""),
            permission_schema=spec.get("permission_schema", {}),
            input_schema=spec.get("input_schema"),
        )
        await repo.create(tool)
        logger.info("Seeded tool: %s (server: %s)", spec["name"], server_name)
