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


def test_the_retired_registry_token_route_must_answer_404_once_the_key_was_accepted():
    assert sweep.registry_token_lines(404, orchestrator_was_read=True) == []
    assert sweep.registry_token_lines(200, orchestrator_was_read=True)[0].startswith("LEAK")


def test_openapi_discovery_keeps_parameterless_get_routes_only():
    spec_doc = {"paths": {"/providers": {"get": {}}, "/providers/{id}": {"get": {}}, "/x": {"post": {}}}}
    assert sweep.get_routes_from_openapi(spec_doc) == ("/providers",)


# ---- #2: the sweep must be able to fail -------------------------------------------------------------
import json  # noqa: E402

import pytest  # noqa: E402

ORCH, CTX, UI = "http://o", "http://c", "http://u"
GITHUB_TOKEN_VALUE = "ghp_plantedGithubToken0123456789"
DB_PASSWORD_VALUE = "planted-db-password-abcdef"
KEYS = {"ORCHESTRATOR_API_KEY": "orch-key-0123456789ab", "CONTEXT_SERVICE_API_KEY": "ctx-key-0123456789abc"}
OPENAPI = {"paths": {"/providers": {"get": {}}, "/providers/{provider_id}": {"get": {}},
                     "/loops": {"get": {}}, "/loops/{loop_id}": {"get": {}}, "/health": {"get": {}}}}


def healthy_routes(extra: dict | None = None) -> dict[str, tuple[int, str]]:
    routes = {
        f"{ORCH}/api/runs": (200, json.dumps([{"id": "r1"}, {"id": "r2"}])),
        f"{ORCH}/api/tasks": (200, json.dumps({"items": [{"id": "t1"}]})),
        f"{ORCH}/api/projects": (200, json.dumps([{"id": "p1"}])),
        f"{ORCH}/api/runs/r1": (200, "{}"), f"{ORCH}/api/runs/r2": (200, "{}"),
        f"{ORCH}/api/runs/r1/output": (200, "out"), f"{ORCH}/api/runs/r1/events": (200, "[]"),
        f"{ORCH}/api/runs/r1/cycles": (200, "[]"), f"{ORCH}/api/tasks/t1": (200, "{}"),
        f"{ORCH}/api/projects/p1": (200, "{}"),
        f"{CTX}/openapi.json": (200, json.dumps(OPENAPI)),
        f"{CTX}/providers": (200, json.dumps([{"id": "prov1"}])), f"{CTX}/providers/prov1": (200, "{}"),
        f"{CTX}/loops": (200, "[]"), f"{CTX}/health": (200, "ok"), f"{UI}/": (200, "<html>"),
        f"{ORCH}/api/github/registry-token": (404, ""),
    }
    for route in ("/api/attention", "/api/settings/github-auth", "/api/settings/platform", "/api/settings/helper",
                  "/api/github/status", "/api/workers/readiness"):
        routes[ORCH + route] = (200, "{}")
    routes.update(extra or {})
    return routes


def run_main(tmp_path, monkeypatch, routes, env=KEYS, extra_args=(), env_files=()):
    for name in ("ORCHESTRATOR_API_KEY", "CONTEXT_SERVICE_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    secrets_file = tmp_path / "worker-secrets.env"
    secrets_file.write_text(f"MODEL_API_KEY={VALUE}\n")
    args = ["--secrets-file", str(secrets_file), "--orchestrator", ORCH, "--context", CTX, "--ui", UI]
    for env_file in env_files:
        args += ["--env-file", str(env_file)]
    return sweep.main(args + list(extra_args), stub_fetch(routes))


def test_a_missing_api_key_stops_the_sweep_naming_the_variable(tmp_path, monkeypatch):
    with pytest.raises(SystemExit) as stopped:
        run_main(tmp_path, monkeypatch, healthy_routes(), env={"ORCHESTRATOR_API_KEY": "orch-key-0123456789ab"})
    assert "CONTEXT_SERVICE_API_KEY" in str(stopped.value)


def test_an_all_401_sweep_fails_and_says_it_could_not_read_the_api(tmp_path, monkeypatch, capsys):
    routes = {url: (401, "") for url in healthy_routes()}
    routes[f"{CTX}/openapi.json"] = (200, json.dumps(OPENAPI))
    routes[f"{UI}/"] = (200, "<html>")
    code = run_main(tmp_path, monkeypatch, routes)
    output = capsys.readouterr().out
    assert code != 0
    assert "sweep could not read the API" in output and "x 401" in output
    assert "OK:" not in output


def test_only_2xx_responses_count_as_checked():
    target = sweep.Target("orchestrator", "http://o", {}, ("/a", "/b", "/c"))
    result = sweep.sweep_target(target, SECRETS, stub_fetch({"http://o/a": (200, "{}"), "http://o/b": (401, ""), "http://o/c": (403, "")}))
    assert result.responses == 1
    assert dict(result.statuses) == {200: 1, 401: 1, 403: 1}


def test_a_401_on_the_registry_token_route_is_not_reported_as_a_live_route(tmp_path, monkeypatch, capsys):
    routes = healthy_routes({f"{ORCH}/api/github/registry-token": (401, "")})
    run_main(tmp_path, monkeypatch, routes)
    output = capsys.readouterr().out
    assert "still answers" not in output
    assert "registry-token" in output and "401" in output


def test_a_live_registry_token_route_after_authenticated_success_is_a_leak(tmp_path, monkeypatch, capsys):
    code = run_main(tmp_path, monkeypatch, healthy_routes({f"{ORCH}/api/github/registry-token": (200, "{}")}))
    assert code == 1
    assert "LEAK /api/github/registry-token still answers (HTTP 200, expected 404)" in capsys.readouterr().out


def test_a_clean_authenticated_sweep_passes_and_reports_statuses_per_target(tmp_path, monkeypatch, capsys):
    assert run_main(tmp_path, monkeypatch, healthy_routes()) == 0
    output = capsys.readouterr().out
    assert "orchestrator" in output and "200 x" in output and "OK:" in output


def test_a_planted_leak_in_a_run_detail_route_is_found_by_name_and_route(tmp_path, monkeypatch, capsys):
    routes = healthy_routes({f"{ORCH}/api/runs/r2/output": (200, f"log {VALUE}"), f"{ORCH}/api/runs/r2": (200, "{}")})
    code = run_main(tmp_path, monkeypatch, routes)
    output = capsys.readouterr().out
    assert code == 1
    assert "LEAK /api/runs/r2/output contains model_api_key" in output
    assert VALUE not in output


def test_a_planted_leak_in_a_context_detail_route_is_found(tmp_path, monkeypatch, capsys):
    code = run_main(tmp_path, monkeypatch, healthy_routes({f"{CTX}/providers/prov1": (200, VALUE)}))
    assert code == 1
    assert "LEAK /providers/prov1 contains model_api_key" in capsys.readouterr().out


def test_detail_routes_take_only_the_first_ten_ids_from_a_list():
    ids = [{"id": f"i{n}"} for n in range(25)]
    fetch = stub_fetch({"http://o/api/runs": (200, json.dumps(ids))})
    routes = sweep.detail_routes("http://o", {}, fetch, {"/api/runs": ("/api/runs/{id}", "/api/runs/{id}/output")})
    assert len(routes) == 20 and "/api/runs/i9" in routes and "/api/runs/i10" not in routes


def test_env_file_values_are_swept_by_name_and_placeholders_are_skipped(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        f"GITHUB_TOKEN={GITHUB_TOKEN_VALUE}\nPOSTGRES_PASSWORD={DB_PASSWORD_VALUE}\n"
        "SHORT_KEY=tiny\nPLACEHOLDER_KEY=xxxxxxxxxxxxxxxx\nOTHER_SECRET=replace-with-your-secret\n"
        "LOCAL_TOKEN=local\nHOST_FACTORY_DIR=/srv/factory/checkout/path\n")
    secrets = sweep.read_env_file_secrets(env_file)
    assert sorted(name.split(":")[1] for name in secrets) == ["github_token", "postgres_password"]
    assert GITHUB_TOKEN_VALUE in secrets.values() and DB_PASSWORD_VALUE in secrets.values()


def test_a_leaked_github_token_from_an_env_file_is_reported_by_name_only(tmp_path, monkeypatch, capsys):
    env_file = tmp_path / ".env"
    env_file.write_text(f"GITHUB_TOKEN={GITHUB_TOKEN_VALUE}\n")
    code = run_main(tmp_path, monkeypatch, healthy_routes({f"{ORCH}/api/settings/github-auth": (200, GITHUB_TOKEN_VALUE)}),
                    env_files=[env_file])
    output = capsys.readouterr().out
    assert code == 1
    assert "/.env:github_token" in output and GITHUB_TOKEN_VALUE not in output


def test_the_api_keys_themselves_are_swept_as_secret_values(tmp_path, monkeypatch, capsys):
    code = run_main(tmp_path, monkeypatch, healthy_routes({f"{ORCH}/api/attention": (200, KEYS["CONTEXT_SERVICE_API_KEY"])}))
    output = capsys.readouterr().out
    assert code == 1 and "context_service_api_key" in output and KEYS["CONTEXT_SERVICE_API_KEY"] not in output
