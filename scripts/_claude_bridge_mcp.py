"""Host-side environment hygiene, MCP staging, and stream-json translation for local_claude_bridge."""
from __future__ import annotations

import asyncio, json, os, shutil, sys, tempfile
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
_CONTAINER_PYTHONS = frozenset({"python", "python3", "/usr/local/bin/python", "/usr/local/bin/python3", "/usr/bin/python", "/usr/bin/python3"})
_CONTAINER_PKG_ROOTS = frozenset({"/pkg", "/opt/factory_pkg", "/factory", "/"})


def build_claude_env(extra_env: Mapping[str, str] | None = None) -> dict[str, str]:
    env = {**os.environ, **(extra_env or {})}
    if env.get("BRIDGE_ALLOW_API_KEY") != "1":
        env.pop("ANTHROPIC_API_KEY", None)
    return env


def stage_rewritten_mcp_config(mcp_json: str | None, orchestrator_url: str | None = None) -> tuple[Path | None, Path | None]:
    if not mcp_json or not mcp_json.strip():
        return None, None
    parsed = json.loads(mcp_json)
    if not isinstance(parsed, Mapping):
        raise ValueError("mcp_json must decode to a JSON object")
    rewritten = rewrite_mcp_payload(parsed, resolve_host_orchestrator_url(orchestrator_url))
    staging_dir = Path(tempfile.mkdtemp(prefix="claude-bridge-mcp-"))
    os.chmod(staging_dir, 0o700)
    mcp_path = staging_dir / "mcp.json"
    mcp_path.write_text(json.dumps(rewritten, indent=2), encoding="utf-8")
    os.chmod(mcp_path, 0o600)
    return mcp_path, staging_dir


def cleanup_staging_dir(staging_dir: Path | None) -> None:
    if staging_dir is not None:
        shutil.rmtree(staging_dir, ignore_errors=True)


def resolve_host_orchestrator_url(orchestrator_url: str | None) -> str:
    default_url = os.environ.get("HOST_ORCHESTRATOR_URL", "http://localhost:3000").rstrip("/")
    if not orchestrator_url:
        return default_url
    cleaned = orchestrator_url.rstrip("/")
    if "orchestrator:8080" in cleaned or "host.docker.internal:8080" in cleaned:
        return default_url
    return cleaned.replace("host.docker.internal", "localhost")


def rewrite_mcp_payload(
    payload: Mapping[str, Any], host_orch_url: str, repo_root: Path = REPO_ROOT, python_executable: str = sys.executable
) -> dict[str, Any]:
    raw_servers = payload.get("mcpServers") if "mcpServers" in payload else payload
    if not isinstance(raw_servers, Mapping):
        raise ValueError("mcpServers must be a JSON object")
    return {"mcpServers": {
        name: _rewrite_server_entry(cfg, host_orch_url, repo_root, python_executable)
        for name, cfg in raw_servers.items() if isinstance(cfg, Mapping)
    }}


def _rewrite_server_entry(entry: Mapping[str, Any], host_orch_url: str, repo_root: Path, python_executable: str) -> dict[str, Any]:
    out = dict(entry)
    cmd = str(out.get("command", ""))
    out["command"] = python_executable if cmd in _CONTAINER_PYTHONS else (_rewrite_text(cmd, host_orch_url, repo_root) if cmd else cmd)
    if isinstance(out.get("args"), list):
        out["args"] = [_rewrite_text(str(a), host_orch_url, repo_root) for a in out["args"]]
    if isinstance(out.get("env"), Mapping):
        out["env"] = {
            k: (str(repo_root) if k == "PYTHONPATH" and str(v) in _CONTAINER_PKG_ROOTS else _rewrite_text(str(v), host_orch_url, repo_root))
            for k, v in out["env"].items()
        }
    return out


def _rewrite_text(value: str, host_orch_url: str, repo_root: Path) -> str:
    updated = value.replace("http://orchestrator:8080", host_orch_url).replace("http://host.docker.internal:8080", host_orch_url).replace("http://host.docker.internal:", "http://localhost:")
    for prefix in ("/opt/factory_pkg", "/pkg"):
        if updated == prefix or updated.startswith(f"{prefix}/"):
            return f"{repo_root}{updated[len(prefix):]}"
    return str(repo_root) if updated == "/factory" else (f"{repo_root}{updated}" if updated.startswith("/factory/") else updated)


async def terminate_process(proc: asyncio.subprocess.Process) -> None:
    if proc.stdin is not None and not proc.stdin.is_closing():
        proc.stdin.close()
    try:
        await _stop_if_running(proc)
    finally:
        # A client that disconnects cancels the wait above. The pipes must still close here, on
        # the live event loop, or garbage collection does it later and the error lands elsewhere.
        transport = getattr(proc, "_transport", None)
        if transport is not None:
            transport.close()


async def _stop_if_running(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    try:
        proc.terminate()
        await asyncio.wait_for(proc.wait(), timeout=1.5)
    except (ProcessLookupError, TimeoutError):
        if proc.returncode is None:
            proc.kill()
            await proc.wait()


@dataclass
class StreamAccumulator:
    text_parts: list[str] = field(default_factory=list)
    saw_stream_deltas: bool = False
    _turn_tokens: int = 0
    _result_tokens: int | None = None
    _assistant_turns: int = 0
    _result_turns: int | None = None

    def feed_line(self, raw_line: str) -> list[dict[str, Any]]:
        line = raw_line.strip()
        if not line:
            return []
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            return []
        return self._dispatch(event) if isinstance(event, Mapping) else []

    def finalize(self) -> dict[str, Any]:
        tokens = self._result_tokens if self._result_tokens is not None else self._turn_tokens
        turns = self._result_turns if self._result_turns is not None else self._assistant_turns
        return {"type": "done", "text": "".join(self.text_parts), "tokens": tokens, "turns": turns or (1 if self.text_parts else 0)}

    def _dispatch(self, event: Mapping[str, Any]) -> list[dict[str, Any]]:
        kind = str(event.get("type") or "")
        if kind == "text_delta":
            return self._delta(str(event.get("text") or ""), partial=True)
        if kind == "stream_event":
            return self._on_stream_event(event)
        if kind == "assistant":
            return self._on_assistant(event)
        if kind == "tool_use":
            return [_tool_event(event)]
        if kind == "result":
            return self._on_result(event)
        if kind == "error":
            return [{"type": "error", "error": str(event.get("error") or event.get("message") or "claude error")}]
        return []

    def _delta(self, text: str, *, partial: bool) -> list[dict[str, Any]]:
        if not text:
            return []
        self.saw_stream_deltas = self.saw_stream_deltas or partial
        self.text_parts.append(text)
        return [{"type": "text_delta", "text": text}]

    def _on_stream_event(self, event: Mapping[str, Any]) -> list[dict[str, Any]]:
        inner = event.get("event")
        delta = inner.get("delta") if isinstance(inner, Mapping) and inner.get("type") == "content_block_delta" else None
        return self._delta(str(delta.get("text") or ""), partial=True) if isinstance(delta, Mapping) and delta.get("type") == "text_delta" else []

    def _on_assistant(self, event: Mapping[str, Any]) -> list[dict[str, Any]]:
        self._assistant_turns += 1
        msg = event.get("message") if isinstance(event.get("message"), Mapping) else {}
        self._turn_tokens += _usage_tokens(msg.get("usage"))
        return [item for blk in (msg.get("content") or []) if isinstance(blk, Mapping) for item in self._on_block(blk)]

    def _on_block(self, block: Mapping[str, Any]) -> list[dict[str, Any]]:
        if block.get("type") == "text" and not self.saw_stream_deltas:
            return self._delta(str(block.get("text") or ""), partial=False)
        return [_tool_event(block)] if block.get("type") == "tool_use" else []

    def _on_result(self, event: Mapping[str, Any]) -> list[dict[str, Any]]:
        if isinstance(event.get("num_turns"), int):
            self._result_turns = event["num_turns"]
        self._result_tokens = event["tokens"] if isinstance(event.get("tokens"), int) else (
            _usage_tokens(event["usage"]) if isinstance(event.get("usage"), Mapping) else self._result_tokens
        )
        if event.get("is_error") or event.get("subtype") == "error":
            return [{"type": "error", "error": str(event.get("error") or event.get("result") or "claude failed")}]
        res = event.get("result")
        return self._delta(res, partial=False) if (not self.text_parts and isinstance(res, str) and res) else []

def _tool_event(raw: Mapping[str, Any]) -> dict[str, Any]:
    return {"type": "tool_use", "id": raw.get("id", ""), "name": raw.get("name", ""), "input": raw.get("input", {})}

def _usage_tokens(usage: Any) -> int:
    return sum(int(usage.get(k) or 0) for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")) if isinstance(usage, Mapping) else 0
