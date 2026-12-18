"""Agent runner CLI — fetches project context, invokes PI, emits JSON to stdout.

Usage:
    python -m factory.agents.agent_runner \\
        --role helper \\
        --project-id <uuid> \\
        --conversation-id <uuid> \\
        --message "What does the gate node do?" \\
        --orchestrator-url http://localhost:5085
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

from factory.agents.orchestrator_client import OrchestratorClient
from factory.agents.prompt_templates import render_prompt_template

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

RECIPES_DIR = Path(__file__).parent.parent / "recipes"
FACTORY_DIR = Path(__file__).parent.parent.parent  # repo root

ROLE_MODULES: dict[str, list[str]] = {
    "qa-functional": [],
    "qa-exploratory": [],
    "end-user-casual": [],
    "end-user-power": [],
    "helper": ["factory.mcp_servers.helper_tools"],
}


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Agent runner — invokes PI for a conversation turn")
    p.add_argument("--role", required=True, choices=list(ROLE_MODULES.keys()))
    p.add_argument("--project-id", required=True)
    p.add_argument("--conversation-id", required=True)
    p.add_argument("--message", required=True)
    p.add_argument("--orchestrator-url", default="http://localhost:5085")
    p.add_argument("--provider", default=None)
    p.add_argument("--model", default=None)
    p.add_argument("--max-tokens", type=int, default=0)
    return p.parse_args()


# ── Context builders ─────────────────────────────────────────────────────────


def build_project_context(project: dict, tasks: list[dict]) -> str:
    """Serialize project state into a compact string for the system prompt."""
    project_tasks = [t for t in tasks if t.get("projectId") == project["id"]]
    context = {
        "id": project["id"],
        "name": project["name"],
        "description": project["description"],
        "repos": [
            {"repo": r["repo"], "repoUrl": r.get("repoUrl"), "techStack": r.get("techStack"), "conventions": r.get("conventions")}
            for r in project.get("repos", [])
        ],
        "goals": [
            {"id": g["id"], "description": g["description"], "status": g["status"]}
            for g in project.get("goals", [])
        ],
        "recent_tasks": [
            {"id": t["id"], "title": t["title"], "status": t["status"], "repo": t["repo"]}
            for t in project_tasks[-10:]
        ],
    }
    return json.dumps(context, separators=(",", ":"))


def build_conversation_history(messages: list[dict]) -> str:
    if not messages:
        return ""
    lines = []
    for m in messages:
        role = "User" if m["role"] == "user" else "Assistant"
        lines.append(f"{role}: {m['content']}")
    return "\n\n".join(lines)


# ── PI invocation ────────────────────────────────────────────────────────────


def render_system_prompt(role: str, project_context: str, conversation_history: str) -> str:
    """Load recipe YAML and render the instructions template via Jinja2."""
    recipe_path = RECIPES_DIR / f"{role}.yaml"
    with open(recipe_path) as f:
        recipe = yaml.safe_load(f)

    instructions = recipe.get("instructions", "")
    return render_prompt_template(instructions, {
        "project_context": project_context,
        "conversation_history": conversation_history,
    })


def build_mcp_json(role: str, orchestrator_url: str) -> str:
    """Build PI MCP config JSON for the given role."""
    python_exe = sys.executable
    servers: dict[str, object] = {}
    for mod in ROLE_MODULES.get(role, []):
        server_name = mod.split(".")[-1]
        env = {"ORCHESTRATOR_URL": orchestrator_url, "PYTHONPATH": str(FACTORY_DIR)}
        servers[server_name] = {"command": python_exe, "args": ["-m", mod], "env": env}

    return json.dumps({"settings": {"toolPrefix": "none", "directTools": True}, "mcpServers": servers})


def invoke_pi(
    role: str,
    project_context: str,
    conversation_history: str,
    message: str,
    conversation_id: str,
    orchestrator_url: str,
    timeout: int = 1800,
    provider: str | None = None,
    model: str | None = None,
) -> str:
    """Invoke PI in RPC mode and return raw stdout (JSONL)."""
    system_prompt = render_system_prompt(role, project_context, conversation_history)
    mcp_json = build_mcp_json(role, orchestrator_url)

    # Stage mcp.json in a temp HOME so PI loads MCP servers.
    # System prompt is passed via --system-prompt to replace PI's default prompt.
    tmp_dir = tempfile.mkdtemp(prefix="pi-agent-")
    pi_dir = os.path.join(tmp_dir, ".pi")
    os.makedirs(pi_dir)
    Path(os.path.join(pi_dir, "mcp.json")).write_text(mcp_json)

    # Build stdin JSONL commands
    stdin_lines: list[str] = []
    if provider:
        set_model: dict[str, str] = {"type": "set_model", "provider": provider}
        if model:
            set_model["modelId"] = model
        stdin_lines.append(json.dumps(set_model))
    stdin_lines.append(json.dumps({"type": "prompt", "message": message}))
    stdin_text = "\n".join(stdin_lines) + "\n"

    env = {**os.environ, "HOME": tmp_dir, "ORCHESTRATOR_URL": orchestrator_url}
    cmd = ["pi", "--mode", "rpc", "--no-session", "--system-prompt", system_prompt]

    logger.info("Invoking PI for role=%s (timeout=%ds)", role, timeout)
    try:
        result = subprocess.run(
            cmd, input=stdin_text, capture_output=True, text=True,
            env=env, timeout=timeout,
        )
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    if result.returncode != 0:
        logger.warning("PI exited with code %d", result.returncode)
        logger.warning("stderr: %s", result.stderr[:500])

    return result.stdout


# ── Output parsing ───────────────────────────────────────────────────────────


class AgentProducedNoOutput(RuntimeError):
    """PI's streaming output carried no assistant text.

    This invocation path (agent_runner.py, not agents.backends.pi.py) shells
    out via subprocess and tracks no turns/tokens/provider_errors, so — unlike
    the sibling path's PIProducedNoTokens (tracker #77) — it has no evidence
    to say WHY the output was empty: provider unreached, model reasoned to
    nothing, or something else. Raised only by callers that opt in via
    parse_agent_output(raise_on_empty=True); tracker #76's headline incident
    was this exact shape (turns=1, tokens=0, no structured response) silently
    reported as success instead.
    """


def parse_agent_output(jsonl: str, *, raise_on_empty: bool = False) -> dict:
    """Parse JSONL output from PI RPC mode.

    Extracts the assistant's reply from PI's streaming text events.

    raise_on_empty=True turns "no assistant text found" into AgentProducedNoOutput
    instead of a manufactured success payload. Off by default because the
    conversational CLI path (main(), below) can legitimately see a turn with no
    text (e.g. a tool-only response) and must keep working; callers that treat
    empty output as this node's own failure (run_agents.py) opt in.
    """
    text_parts: list[str] = []
    for line in jsonl.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue

        if event.get("type") == "message_update":
            inner = event.get("assistantMessageEvent", {})
            if inner.get("type") == "text_delta":
                delta = inner.get("delta", "")
                if delta:
                    text_parts.append(delta)

    full_text = "".join(text_parts).strip()
    if not full_text:
        logger.warning("No assistant text found in PI output")
        if raise_on_empty:
            raise AgentProducedNoOutput(
                "PI produced no assistant text "
                "(turns/tokens not tracked on this invocation path)"
            )
        return {"response": "Agent completed but returned no structured response."}
    return {"response": full_text}


# ── Main ─────────────────────────────────────────────────────────────────────


def main() -> None:
    args = parse_args()
    client = OrchestratorClient(args.orchestrator_url)

    logger.info("Fetching project context for %s", args.project_id)
    project = client.get_project(args.project_id)
    tasks = client.list_tasks()

    conv = client.get_conversation(args.project_id, args.role)
    messages: list[dict] = conv.get("messages", []) if conv else []

    project_context = build_project_context(project, tasks)

    conversation_history = build_conversation_history(messages)

    stdout = invoke_pi(
        role=args.role,
        project_context=project_context,
        conversation_history=conversation_history,
        message=args.message,
        conversation_id=args.conversation_id,
        orchestrator_url=args.orchestrator_url,
        provider=args.provider,
        model=args.model,
    )

    print(json.dumps(parse_agent_output(stdout)))


if __name__ == "__main__":
    main()
