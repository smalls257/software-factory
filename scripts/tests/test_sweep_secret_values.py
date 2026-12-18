"""The live-check sweep must find a planted secret value and never print one.

Violation prevented: Paper Tiger. A sweep that cannot fail proves nothing, so the first test plants a
value in a stub response and demands a LEAK line naming the secret. The second guards the sweep itself:
its output is names only.
"""
import importlib.util
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "sweep_secret_values.py"
spec = importlib.util.spec_from_file_location("sweep_secret_values", SCRIPT)
sweep = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = sweep
spec.loader.exec_module(sweep)

VALUE = "sk-planted-value-0123456789"
SECRETS = {"model_api_key": VALUE, "ssh_deploy_key": "another-planted-value-987"}


def stub_fetch(routes: dict[str, tuple[int, str]]):
    def fetch(method: str, url: str, headers: dict) -> tuple[int, str]:
        return routes.get(url, (404, ""))
    return fetch


def test_parse_secrets_file_maps_lowercase_names_to_values_and_skips_comments():
    parsed = sweep.parse_secrets_file("# note\nMODEL_API_KEY=abc12345\n\nSSH_DEPLOY_KEY='q w e r t y u i'\n")
    assert parsed == {"model_api_key": "abc12345", "ssh_deploy_key": "q w e r t y u i"}


def test_a_planted_value_in_any_response_is_reported_by_secret_name_and_route():
    target = sweep.Target("context", "http://c", {}, ("/providers", "/agents"))
    fetch = stub_fetch({"http://c/providers": (200, f'[{{"env_vars": {{"K": "{VALUE}"}}}}]'), "http://c/agents": (200, "[]")})
    result = sweep.sweep_target(target, SECRETS, fetch)
    assert result.responses == 2
    assert result.leaks == [("/providers", "model_api_key")]


def test_clean_responses_report_no_leaks():
    target = sweep.Target("context", "http://c", {}, ("/providers",))
    fetch = stub_fetch({"http://c/providers": (200, '[{"env_vars": {"K": "secret://model_api_key"}}]')})
    assert sweep.sweep_target(target, SECRETS, fetch).leaks == []


def test_report_lines_contain_names_never_values():
    result = sweep.SweepResult(responses=3, leaks=[("/providers", "model_api_key")])
    lines = "\n".join(sweep.report_lines([result], secret_count=2))
    assert "LEAK /providers contains model_api_key" in lines
    assert VALUE not in lines


def test_the_retired_registry_token_route_must_answer_404():
    gone = sweep.registry_token_route_is_gone("http://o", {}, stub_fetch({"http://o/api/github/registry-token": (404, "")}))
    alive = sweep.registry_token_route_is_gone("http://o", {}, stub_fetch({"http://o/api/github/registry-token": (200, "{}")}))
    assert gone and not alive


def test_openapi_discovery_keeps_parameterless_get_routes_only():
    spec_doc = {"paths": {"/providers": {"get": {}}, "/providers/{id}": {"get": {}}, "/x": {"post": {}}}}
    assert sweep.get_routes_from_openapi(spec_doc) == ("/providers",)
