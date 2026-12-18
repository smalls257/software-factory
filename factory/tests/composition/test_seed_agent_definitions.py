"""The seeder reports what actually happened.

Modelled on tracker #117: the blueprint seeder printed `skipped` on a conflict
and exited 0, so a graph change could never reach production while looking like
it had. A seeder whose exit code cannot distinguish "wrote it" from "could not"
is not a deployment step, it is a wish.
"""
from unittest import mock

import httpx
import pytest

from factory.scripts.seed_agent_definitions import _catalog_node_name, seed_agent_definitions


class _RecordingRepo:
    def __init__(self, fail_on: set[str] | None = None):
        self.written: list[dict] = []
        self._fail_on = fail_on or set()

    async def upsert_agent_definition(self, definition: dict) -> None:
        if definition["name"] in self._fail_on:
            raise RuntimeError("write rejected")
        self.written.append(definition)


@pytest.fixture
def no_upstream_sources(monkeypatch):
    """Stub out the catalog-node / agent-profile fetch so tests that exercise
    only the write path never attempt a real HTTP call. The fetch itself is
    covered by test_a_missing_source_seeds_with_no_binding_for_it and
    test_a_non_2xx_source_fetch_fails_the_role below, which patch httpx
    directly instead of using this fixture."""
    async def _absent_source(client, url):
        return None

    monkeypatch.setattr("factory.scripts.seed_agent_definitions._fetch_source", _absent_source)


@pytest.mark.asyncio
async def test_every_requested_role_is_written(no_upstream_sources):
    repo = _RecordingRepo()

    result = await seed_agent_definitions(repo, roles=["pull_request_risk_scorer"])

    assert {d["name"] for d in repo.written} == {"pull_request_risk_scorer"}
    assert result.exit_code == 0


@pytest.mark.asyncio
async def test_a_failed_write_produces_a_non_zero_exit_code(no_upstream_sources):
    repo = _RecordingRepo(fail_on={"pull_request_risk_scorer"})

    result = await seed_agent_definitions(repo, roles=["pull_request_risk_scorer"])

    assert result.exit_code != 0
    assert "pull_request_risk_scorer" in result.failures


@pytest.mark.asyncio
async def test_reseeding_writes_again_without_erroring(no_upstream_sources):
    repo = _RecordingRepo()

    await seed_agent_definitions(repo, roles=["pull_request_risk_scorer"])
    second = await seed_agent_definitions(repo, roles=["pull_request_risk_scorer"])

    assert second.exit_code == 0
    assert len(repo.written) == 2  # upsert, so both calls write; neither errors


@pytest.mark.asyncio
async def test_a_non_2xx_response_is_a_failure_not_a_silent_skip():
    """A 4xx/5xx from context-service must surface as a failed role.

    Tracker #117's seeder printed `skipped` on a 409 and exited 0, so a change
    could never reach production while looking like it had. An HTTP writer that
    swallowed a non-2xx would reproduce that exactly.
    """
    from factory.scripts.seed_agent_definitions import HttpAgentDefinitionWriter

    writer = HttpAgentDefinitionWriter("http://unused")

    async def _conflict(*args, **kwargs):
        request = httpx.Request("POST", "http://unused/agent-definitions")
        return httpx.Response(409, request=request)

    with mock.patch("httpx.AsyncClient.post", new=_conflict):
        with pytest.raises(httpx.HTTPStatusError):
            await writer.upsert_agent_definition({"name": "test-coder"})


@pytest.mark.asyncio
async def test_a_missing_source_seeds_with_no_binding_for_it():
    """A 404 from either source is a legitimate 'declared nothing' — not a
    reason to fail the role. Every pipeline role's catalog node and agent
    profile are absent in a fresh registry, so this is the common case, not
    an edge case."""
    repo = _RecordingRepo()

    async def _not_found(self, url, **kwargs):
        request = httpx.Request("GET", url)
        return httpx.Response(404, request=request)

    with mock.patch("httpx.AsyncClient.get", new=_not_found):
        result = await seed_agent_definitions(repo, roles=["pull_request_risk_scorer"])

    assert result.exit_code == 0
    assert repo.written[0]["model_binding"] is None
    assert repo.written[0]["derived_from"].get("catalog_node") is None


@pytest.mark.asyncio
async def test_a_bug_in_derivation_propagates_instead_of_being_filed_as_a_failure(
    no_upstream_sources, monkeypatch
):
    """The over-broad try that used to wrap disk read + YAML parse + pure
    derivation + write made a typo indistinguishable from a genuine write
    failure. A TypeError out of derive_agent_definition (a programming
    error, not a data problem) must now abort instead of landing quietly in
    `result.failures`."""
    def _broken_derivation(*args, **kwargs):
        raise TypeError("boom: not a data problem")

    monkeypatch.setattr(
        "factory.scripts.seed_agent_definitions.derive_agent_definition", _broken_derivation
    )
    repo = _RecordingRepo()

    with pytest.raises(TypeError, match="boom"):
        await seed_agent_definitions(repo, roles=["pull_request_risk_scorer"])


def test_catalog_node_name_is_explicit_for_registered_roles():
    assert _catalog_node_name("pull_request_risk_scorer") == "score_pull_request_risk"


def test_catalog_node_name_raises_loudly_for_an_unregistered_role():
    """A role added to PIPELINE_ROLES without a matching entry in
    _CATALOG_NODE_NAMES must fail loudly here rather than silently guessing
    a name via string transform and having the resulting 404 read as 'this
    role legitimately has no catalog node.'"""
    with pytest.raises(KeyError, match="unregistered-role"):
        _catalog_node_name("unregistered-role")


def _sourced_get(catalog_defaults: dict | None, profile: dict | None):
    """Route AsyncClient.get by URL shape so a test can hand back a distinct
    catalog-node body and agent-profile body — the divergence check needs
    both sources present at once, unlike no_upstream_sources above."""

    async def _get(self, url, **kwargs):
        request = httpx.Request("GET", url)
        if "/api/catalog/nodes/" in url:
            body = None if catalog_defaults is None else {"name": "pull_request_risk_scorer", "defaults": catalog_defaults}
        else:
            body = profile
        if body is None:
            return httpx.Response(404, request=request)
        return httpx.Response(200, json=body, request=request)

    return _get


@pytest.mark.asyncio
async def test_divergent_model_logs_a_warning_naming_both_values_and_the_winner(caplog):
    repo = _RecordingRepo()
    get = _sourced_get(
        {"model": "qwen/qwen3.6-35b-a3b"}, {"model": "google/gemma-4-e4b"}
    )

    with mock.patch("httpx.AsyncClient.get", new=get):
        with caplog.at_level("WARNING"):
            result = await seed_agent_definitions(repo, roles=["pull_request_risk_scorer"])

    assert result.exit_code == 0
    [record] = [r for r in caplog.records if "agent_definition_divergence" in r.message]
    assert "role=pull_request_risk_scorer" in record.message
    assert "field=model" in record.message
    assert "qwen/qwen3.6-35b-a3b" in record.message
    assert "google/gemma-4-e4b" in record.message
    assert "winner=catalog" in record.message


@pytest.mark.asyncio
async def test_divergent_provider_id_logs_a_warning_naming_both_values_and_the_winner(caplog):
    repo = _RecordingRepo()
    get = _sourced_get(
        {"provider_id": "catalog-provider"}, {"provider_id": "profile-provider"}
    )

    with mock.patch("httpx.AsyncClient.get", new=get):
        with caplog.at_level("WARNING"):
            result = await seed_agent_definitions(repo, roles=["pull_request_risk_scorer"])

    assert result.exit_code == 0
    [record] = [r for r in caplog.records if "agent_definition_divergence" in r.message]
    assert "field=provider_id" in record.message
    assert "catalog-provider" in record.message
    assert "profile-provider" in record.message
    assert "winner=catalog" in record.message


@pytest.mark.asyncio
async def test_agreeing_sources_log_no_divergence_warning(caplog):
    """The one that stops this from becoming noise: identical values across
    both homes are not a conflict and must not warn."""
    repo = _RecordingRepo()
    get = _sourced_get(
        {"model": "qwen/qwen3.6-35b-a3b"}, {"model": "qwen/qwen3.6-35b-a3b"}
    )

    with mock.patch("httpx.AsyncClient.get", new=get):
        with caplog.at_level("WARNING"):
            result = await seed_agent_definitions(repo, roles=["pull_request_risk_scorer"])

    assert result.exit_code == 0
    assert not [r for r in caplog.records if "agent_definition_divergence" in r.message]


@pytest.mark.asyncio
async def test_absent_profile_logs_no_divergence_warning(caplog):
    """pull_request_risk_scorer genuinely has no agent_scoring_profiles row. Absence is
    not disagreement — a source that declared nothing cannot conflict."""
    repo = _RecordingRepo()
    get = _sourced_get({"model": "qwen/qwen3.6-35b-a3b"}, None)

    with mock.patch("httpx.AsyncClient.get", new=get):
        with caplog.at_level("WARNING"):
            result = await seed_agent_definitions(repo, roles=["pull_request_risk_scorer"])

    assert result.exit_code == 0
    assert not [r for r in caplog.records if "agent_definition_divergence" in r.message]


@pytest.mark.asyncio
async def test_a_non_2xx_source_fetch_fails_the_role():
    """A 500 fetching the catalog node must fail the role exactly like a
    failed write would — a context-service outage must not look like every
    role simply having no catalog row."""
    repo = _RecordingRepo()

    async def _server_error(self, url, **kwargs):
        request = httpx.Request("GET", url)
        return httpx.Response(500, request=request)

    with mock.patch("httpx.AsyncClient.get", new=_server_error):
        result = await seed_agent_definitions(repo, roles=["pull_request_risk_scorer"])

    assert result.exit_code != 0
    assert "pull_request_risk_scorer" in result.failures
    assert repo.written == []
