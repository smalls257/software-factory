"""Tests for helper_tools MCP server — verifies read-only tools return expected data."""

from __future__ import annotations

import json
import re
from pathlib import Path
from unittest.mock import patch

_REPO = Path(__file__).resolve().parents[2]


class TestGetProjectSummary:
    def test_returns_formatted_summary(self):
        fake_project = {
            "id": "p1",
            "name": "My App",
            "phase": "Executing",
            "description": "A test app",
            "repos": [{"repo": "acme/app"}],
            "goals": [{"id": "g1", "title": "Build login", "status": "Active"}],
        }
        with patch("factory.mcp_servers.helper_tools.read_tools._get", return_value=fake_project):
            from factory.mcp_servers.helper_tools.read_tools import _get_project_summary
            result = json.loads(_get_project_summary("p1"))

        assert result["name"] == "My App"
        assert result["phase"] == "Executing"
        assert len(result["repos"]) == 1
        assert len(result["goals"]) == 1


class TestGetTaskStatus:
    def test_returns_task_with_runs(self):
        fake_task = {
            "id": "t1",
            "title": "Fix bug",
            "status": "Running",
            "runs": [{"id": "r1", "status": "Running", "attempt": 1}],
        }
        with patch("factory.mcp_servers.helper_tools.read_tools._get", return_value=fake_task):
            from factory.mcp_servers.helper_tools.read_tools import _get_task_status
            result = json.loads(_get_task_status("t1"))

        assert result["title"] == "Fix bug"
        assert result["status"] == "Running"


class TestListItemsNeedingDecision:
    def test_asks_only_for_unresolved_items(self):
        fake_items = [{"eventType": "gate_waiting", "message": "Waiting at gate", "resolvedAt": None}]
        with patch("factory.mcp_servers.helper_tools.read_tools._get", return_value=fake_items) as get:
            from factory.mcp_servers.helper_tools.read_tools import _list_items_needing_decision
            result = json.loads(_list_items_needing_decision(limit=10))

        assert get.call_args.args[0] == "/api/attention?resolved=false&limit=10"
        assert result[0]["eventType"] == "gate_waiting"


# The unit tests above stub _get, so they stay green when the orchestrator drops a route; this
# ties every path the tools call to a GET route the orchestrator's controllers actually declare.
class TestToolPathsExistInTheOrchestrator:
    def test_every_called_path_is_a_declared_get_route(self):
        missing = sorted(_called_paths() - _declared_get_routes())
        assert not missing, f"helper tools call orchestrator routes that do not exist: {missing}"


def _normalize(path: str) -> str:
    path = path.split("?", 1)[0].strip("/")
    return re.sub(r"\{[^}]*\}", "{}", path)


def _called_paths() -> set[str]:
    source = (_REPO / "factory/mcp_servers/helper_tools/read_tools.py").read_text()
    paths = {_normalize(p) for p in re.findall(r'_get\(f?"([^"]+)"\)', source)}
    assert paths, "found no _get calls; the scan no longer matches read_tools.py"
    return paths


def _declared_get_routes() -> set[str]:
    routes: set[str] = set()
    for controller in (_REPO / "orchestrator/src/FactoryOrchestrator.Api/Controllers").glob("*.cs"):
        source = controller.read_text()
        prefix = re.search(r'\[Route\("([^"]+)"\)\]', source)
        base = prefix.group(1) if prefix else ""
        for template in re.findall(r'\[HttpGet(?:\("([^"]*)"\))?\]', source):
            full = template if template.startswith("api/") else f"{base}/{template}"
            routes.add(_normalize(full))
    return routes


class TestNoWriteTools:
    def test_read_tools_module_has_no_write_functions(self):
        import inspect
        from factory.mcp_servers.helper_tools import read_tools
        public_fns = [
            name for name, _ in inspect.getmembers(read_tools, inspect.isfunction)
            if not name.startswith("_")
        ]
        write_keywords = ["create", "update", "delete", "approve", "reject", "save", "clear", "kill"]
        for name in public_fns:
            for keyword in write_keywords:
                assert keyword not in name.lower(), f"Function '{name}' looks like a write operation"
