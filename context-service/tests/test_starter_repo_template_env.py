"""The shipped starter repo must sync: its MCP env may hold only references and listed non-secret keys.

Violation prevented: Paper Tiger. Migration 061 and the write-time rule refuse a plain value on an unlisted
key, so a template that still ships `AWS_ROLE_ARN: "${...}"` passes review and is refused at the first sync.
"""
from pathlib import Path

from src.core.secret_view import env_literal_problem
from src.git_sync_parsers import parse_repository

STARTER = Path(__file__).resolve().parents[2] / "templates" / "starter-repo"


def test_every_mcp_server_in_the_starter_repo_passes_the_stored_env_rule():
    servers = parse_repository(STARTER).mcp_servers
    assert servers, "the starter repo ships an MCP server; the parser found none"
    assert [(s.name, env_literal_problem({**s.env_vars, **s.headers})) for s in servers if env_literal_problem({**s.env_vars, **s.headers})] == []
