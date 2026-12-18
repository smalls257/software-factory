"""S8: one bash-bounds policy, carried to both engines (design D6, finding F9)."""

from __future__ import annotations

import json
import re
from pathlib import Path

from factory.agents.backends._cli_env import CLI_TOOLS_OFFERED_UP_FRONT, build_cli_argv, forwarded_sandbox_env
from factory.engines import bash_bounds, interfaces

_FACTORY = Path(bash_bounds.__file__).resolve().parents[1]


def _argv() -> list[str]:
    return build_cli_argv(engine_bin="cli-stub", system_prompt="", task_prompt="t", clean_env={}, max_turns=3)


def test_interface_stub_delegates_to_the_bounds_module():
    assert interfaces.bash_bounds_env() == bash_bounds.bash_bounds_env()


def test_pi_env_carries_all_three_numbers_as_strings():
    assert bash_bounds.bash_bounds_env() == {
        "FACTORY_BASH_DEFAULT_TIMEOUT_SECONDS": "180",
        "FACTORY_BASH_CEILING_TIMEOUT_SECONDS": "600",
        "FACTORY_BASH_OUTPUT_CAP_CHARS": "4000",
    }


def test_cli_launch_carries_the_settings_fragment_in_milliseconds():
    argv = _argv()
    fragment = json.loads(argv[argv.index("--settings") + 1])
    assert fragment["env"] == {
        "BASH_DEFAULT_TIMEOUT_MS": "180000", "BASH_MAX_TIMEOUT_MS": "600000", "BASH_MAX_OUTPUT_LENGTH": "4000",
        **bash_bounds.CLI_KILL_AT_TIMEOUT, **CLI_TOOLS_OFFERED_UP_FRONT,
    }


def test_cli_launch_offers_every_granted_tool_up_front():
    """Run de1c56cf: with tool search on, the submit tool hid behind an uncallable placeholder."""
    argv = _argv()
    fragment = json.loads(argv[argv.index("--settings") + 1])
    assert fragment["env"]["ENABLE_TOOL_SEARCH"] == "false"


def test_bounds_values_survive_the_sandbox_env_filter():
    env = {**bash_bounds.bash_bounds_env(), "UNRELATED_SECRET": "x"}
    forwarded = forwarded_sandbox_env(env)
    assert {k: forwarded[k] for k in bash_bounds.PI_BOUNDS_ENV_KEYS} == bash_bounds.bash_bounds_env()
    assert "UNRELATED_SECRET" not in forwarded


def test_cli_setting_names_are_recorded_with_the_version_they_were_read_from():
    assert re.fullmatch(r"\d+\.\d+\.\d+", bash_bounds.CLI_SETTINGS_READ_FROM_VERSION)


def test_the_numbers_are_defined_in_this_module_only():
    own = Path(bash_bounds.__file__).resolve()
    pattern = re.compile(r"DEFAULT_TIMEOUT_SECONDS\s*=\s*180|CEILING_TIMEOUT_SECONDS\s*=\s*600|OUTPUT_CAP_CHARS\s*=\s*4000")
    sources = [p for p in _FACTORY.rglob("*") if p.suffix in {".py", ".ts"} and "node_modules" not in p.parts]
    definers = [p for p in sources if p != own and "tests" not in p.parts and not p.name.endswith(".test.ts")
                and pattern.search(p.read_text())]
    assert definers == []
