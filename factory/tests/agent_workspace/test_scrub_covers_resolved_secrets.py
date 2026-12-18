"""Violation prevented: Infected Core at hand-over. Resolved values still reach a Codespace, so the scrub must still cover them.

Resolution happens before create_sandbox, so the env file is the only on-disk copy of a resolved value;
if either half of that regresses, a kept Codespace hands a person the keys.
"""
from factory.agent_workspace._codespaces_scrub import scrub_steps
from factory.agent_workspace._codespaces_ssh import REMOTE_ENV_FILE
from factory.engines.selection import ENGINE_ENV_KEYS


def test_scrub_still_removes_the_env_file_and_kills_engine_stamped_processes():
    steps = dict(scrub_steps())
    assert steps[f"remove {REMOTE_ENV_FILE}"] == ["rm", "-f", REMOTE_ENV_FILE]
    kill = steps["stop the run's leftover processes"][-1]
    assert all(key in kill for key in ENGINE_ENV_KEYS)
