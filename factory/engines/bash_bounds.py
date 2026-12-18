"""The one place the agent bash bounds are defined (design D6).

Prevents a Distributed Monolith: the numbers used to live twice, hand-kept equal in TypeScript
and in a Python file that no longer exists (finding F9). Every engine now receives these values
from here, each through its own native mechanism, so a change touches one file.

Pure data, no I/O (Buffer).
"""

from __future__ import annotations

# 180 s: defect #41 measured 78% of agent bash calls omitting a timeout, and a hung command (a
# lingering MSBuild node holding a pipe open) then blocked the node until the outer activity
# timeout killed the whole attempt and discarded every prior turn. Coder attempts average about
# 2.7 minutes across many commands, so one command is a small slice of that.
DEFAULT_TIMEOUT_SECONDS = 180

# 600 s: covers docker builds and full test suites while staying under the 900 s turn budget and
# the 1800 s outer wall, so a model asking for "as long as it takes" gets a bounded wait.
CEILING_TIMEOUT_SECONDS = 600

# 4000 chars: partial output must be present but bounded, or a timeout on a chatty command just
# moves the hang into printing megabytes back to the model (defect #33 produced hundreds of KB).
# A `dotnet build` or `dotnet test` summary at `-v minimal` is a few hundred to about 1500
# characters even for a multi-project solution, so 4000 clears it with headroom.
OUTPUT_CAP_CHARS = 4000

# Names the pi extension reads. TypeScript holds no defaults, so a launch that forgets them fails.
PI_DEFAULT_TIMEOUT_ENV = "FACTORY_BASH_DEFAULT_TIMEOUT_SECONDS"
PI_CEILING_TIMEOUT_ENV = "FACTORY_BASH_CEILING_TIMEOUT_SECONDS"
PI_OUTPUT_CAP_ENV = "FACTORY_BASH_OUTPUT_CAP_CHARS"
PI_BOUNDS_ENV_KEYS = (PI_DEFAULT_TIMEOUT_ENV, PI_CEILING_TIMEOUT_ENV, PI_OUTPUT_CAP_ENV)

# Setting names the CLI engine reads for its own bash tool, in milliseconds except the output
# length. Read from the CLI binary reporting version 2.1.348 (`--version`), the build whose
# `--settings <file-or-json>` flag carries them. The repo pins no CLI version (the worker image
# installs the unpinned package), so this is the version the names were verified against, not a
# pin. Re-read them when the conformance suite's CLI changes.
CLI_SETTINGS_READ_FROM_VERSION = "2.1.348"
CLI_DEFAULT_TIMEOUT_MS = "BASH_DEFAULT_TIMEOUT_MS"
CLI_CEILING_TIMEOUT_MS = "BASH_MAX_TIMEOUT_MS"
CLI_OUTPUT_CAP_CHARS = "BASH_MAX_OUTPUT_LENGTH"
# Without it the CLI does not kill a command at its timeout: it moves it to the background and, in
# print mode, stays alive until that command ends, so a hung command held a Tier 2 run for 600 s.
# Read from the CLI binary reporting version 2.1.351; with it set, the timeout reports exit 143.
CLI_KILL_AT_TIMEOUT = {"CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1"}


def bash_bounds_env() -> dict[str, str]:
    """Environment values the pi bounded-bash extension reads at startup."""
    return {
        PI_DEFAULT_TIMEOUT_ENV: str(DEFAULT_TIMEOUT_SECONDS),
        PI_CEILING_TIMEOUT_ENV: str(CEILING_TIMEOUT_SECONDS),
        PI_OUTPUT_CAP_ENV: str(OUTPUT_CAP_CHARS),
    }


# Each pi bound and the CLI setting carrying the same bound, with the unit factor between them.
_CLI_SETTING_FOR = {
    PI_DEFAULT_TIMEOUT_ENV: (CLI_DEFAULT_TIMEOUT_MS, 1000),
    PI_CEILING_TIMEOUT_ENV: (CLI_CEILING_TIMEOUT_MS, 1000),
    PI_OUTPUT_CAP_ENV: (CLI_OUTPUT_CAP_CHARS, 1),
}


def cli_settings_fragment() -> dict:
    """Settings JSON fragment (for `--settings`) that bounds the CLI engine's own bash tool.

    Derived from bash_bounds_env, not from the constants: when the two read the constants apart, a
    change to the pi values (Tier 2 shortens them) left the CLI on 180 s and the engines disagreed.
    """
    bounds = bash_bounds_env()
    return {"env": {**CLI_KILL_AT_TIMEOUT, **{setting: str(int(bounds[key]) * factor)
                    for key, (setting, factor) in _CLI_SETTING_FOR.items() if key in bounds}}}
