"""What a kept Codespace is cleaned of before a person is handed the keys.

Violation prevented: Infected Core at the hand-over. The run's secrets live in three places, not one:
the env file, the command line and environment of agent processes started through `env K=V`, and
what the engine wrote to disk. Scrubbing only the file leaves the other two readable by `ps` and
`cat /proc/*/environ`.
"""

from __future__ import annotations

from factory.agent_workspace._codespaces_ssh import CONTAINER_WORKSPACE, REMOTE_ENV_FILE
from factory.engines.selection import ENGINE_ENV_KEYS

# Written by factory.agents.backends.cli (staged MCP config) and _pi_workspace (pi config); both carry tokens.
_STAGED_MCP_GLOB = "/tmp/.factory_cli_mcp_*.json"
_PI_DIRS = ('"$HOME/.pi"', f"{CONTAINER_WORKSPACE}/.pi")

# Every engine launch carries the engine stamp in its env, so a process holding one belongs to a run.
# The session leader is spared: it is this very scrub's ssh session, whose env came from the env file.
_KILL_RUN_PROCESSES = (
    'me=$(ps -o sid= -p $$ | tr -d " "); '
    "for dir in /proc/[0-9]*; do pid=${dir#/proc/}; "
    '[ "$(ps -o sid= -p "$pid" 2>/dev/null | tr -d " ")" = "$me" ] && continue; '
    f"tr '\\0' '\\n' < \"$dir/environ\" 2>/dev/null | grep -qE '^({'|'.join(sorted(ENGINE_ENV_KEYS))})=' "
    '&& kill -KILL "$pid" 2>/dev/null; done; exit 0'
)
# The engine's own session directory is vendor data this module may not name, so transcripts are found
# by what they are (jsonl) and when they were written (after the env file the run started with).
_REMOVE_TRANSCRIPTS = (
    f'find "$HOME" -mindepth 2 -type f -name "*.jsonl" -path "$HOME/.*" -newer {REMOTE_ENV_FILE} -delete; exit 0'
)


# The run token is a GitHub App installation token, which GitHub lets its holder revoke; a PAT is not
# revocable this way, and that is said aloud rather than reported as success.
_REVOKE_RUN_TOKEN = (
    f"set -a; [ -f {REMOTE_ENV_FILE} ] && . {REMOTE_ENV_FILE}; set +a; "
    '[ -n "${GITHUB_TOKEN:-}" ] || { echo "no run token to revoke"; exit 0; }; '
    'curl -fsS -o /dev/null -X DELETE -H "Authorization: Bearer $GITHUB_TOKEN" '
    "https://api.github.com/installation/token && echo revoked "
    '|| echo "run token is not revocable (a personal access token); it stays valid until its owner revokes it"; exit 0'
)


def scrub_steps() -> list[tuple[str, list[str]]]:
    """Ordered (label, argv). Processes die first so nothing rewrites a file after it is removed."""
    return [
        ("stop the run's leftover processes", ["bash", "-c", _KILL_RUN_PROCESSES]),
        ("remove engine session transcripts", ["bash", "-c", _REMOVE_TRANSCRIPTS]),
        ("revoke the run's GitHub token", ["bash", "-c", _REVOKE_RUN_TOKEN]),
        ("remove staged engine config", ["bash", "-c", f"rm -rf -- {_STAGED_MCP_GLOB} {' '.join(_PI_DIRS)}"]),
        (f"remove {REMOTE_ENV_FILE}", ["rm", "-f", REMOTE_ENV_FILE]),
    ]
