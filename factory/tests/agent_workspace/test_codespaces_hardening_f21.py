"""F-21: a Codespace gets tunnels to the exact model endpoint only, and the hand-over scrub covers every secret location."""
from factory.agent_workspace._codespaces_scrub import scrub_steps
from factory.agent_workspace._codespaces_ssh import REMOTE_ENV_FILE, _reverse_forwards


def test_the_model_tunnel_reaches_only_the_endpoints_own_host_and_port():
    flags = _reverse_forwards({"PI_BASE_URL": "http://10.0.0.7:8089/v1"})
    assert flags == ["-R", "8089:10.0.0.7:8089"]


def test_a_public_model_host_gets_no_tunnel():
    assert _reverse_forwards({"PI_BASE_URL": "https://models.example.com/v1"}) == []


def test_the_scrub_covers_processes_transcripts_staged_config_and_the_env_file():
    steps = dict(scrub_steps())
    removal = " ".join(steps["remove staged engine config"])
    assert "/tmp/.factory_cli_mcp_*.json" in removal and ".pi" in removal
    assert "*.jsonl" in " ".join(steps["remove engine session transcripts"])
    assert list(steps)[-1].startswith("remove ")


def test_a_langfuse_url_gets_no_tunnel_so_the_codespace_cannot_reach_prompts_and_completions():
    env = {"PI_BASE_URL": "http://10.0.0.7:8089/v1", "LANGFUSE_HOST": "http://10.0.0.8:3002", "LANGFUSE_BASE_URL": "http://10.0.0.8:3002"}
    assert _reverse_forwards(env) == ["-R", "8089:10.0.0.7:8089"]


def test_the_run_github_token_is_revoked_before_the_env_file_holding_it_is_removed():
    labels = [label for label, _ in scrub_steps()]
    revoke = next(i for i, label in enumerate(labels) if "revoke" in label)
    assert revoke < labels.index(f"remove {REMOTE_ENV_FILE}")
    command = " ".join(dict(scrub_steps())[labels[revoke]])
    assert "-X DELETE" in command and "/installation/token" in command and REMOTE_ENV_FILE in command


def test_revoking_a_token_that_cannot_be_revoked_is_reported_not_swallowed():
    command = " ".join(dict(scrub_steps())["revoke the run's GitHub token"])
    assert "not revocable" in command
