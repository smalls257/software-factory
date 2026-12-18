"""Per-run artifact sink — writes provenance for every role invocation.

Every call to run_pi writes a directory under FACTORY_ARTIFACTS_DIR
(default: run-artifacts/) keyed by task_id:

    run-artifacts/<task_id>/
      meta.json                 role, model, timings, result
      rendered/
        system.md               fully-resolved system prompt
        task.md                 fully-resolved task prompt
        model_config.json       provider, model id, base_url
        mcp_servers.json        MCP server config passed to PI
      stream/
        pi_events.jsonl         raw PI RPC events (one JSON per line)
        pipeline_events.jsonl   pipeline transitions (written by routing code)
      outputs/
        response.txt            final assistant text
        structured.json         parsed structured output (when present)
      result.json               succeeded, status, tokens, returncode

meta.json and rendered/* are written BEFORE the PI subprocess starts so
that a crashed run still leaves readable inputs on disk.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

_DEFAULT_ARTIFACTS_DIR = "run-artifacts"


@dataclass
class ArtifactsSink:
    """Accumulates run provenance and writes it to a per-task directory.

    Lifecycle:
      1. sink = ArtifactsSink.for_task(task_id, role_name)
      2. sink.write_meta(...)           # before PI starts
      3. sink.write_rendered(...)       # before PI starts
      4. sink passed as callback to pi.run_pi — appends events as they arrive
      5. sink.finalize(result)          # after PI exits
    """

    task_id: str
    role: str
    root: Path

    @classmethod
    def for_task(
        cls,
        task_id: str,
        role: str,
        *,
        base_dir: str | None = None,
    ) -> "ArtifactsSink":
        base = Path(base_dir or os.environ.get("FACTORY_ARTIFACTS_DIR", _DEFAULT_ARTIFACTS_DIR))
        root = base / task_id
        root.mkdir(parents=True, exist_ok=True)
        return cls(task_id=task_id, role=role, root=root)

    # ── Pre-run writes ────────────────────────────────────────────────────────

    def write_meta(
        self,
        *,
        recipe: str,
        model_provider: str | None,
        model_id: str | None,
        base_url: str | None,
        params: dict | None = None,
    ) -> None:
        """Write meta.json before the run starts."""
        meta = {
            "task_id": self.task_id,
            "role": self.role,
            "recipe": recipe,
            "started_at": datetime.now(timezone.utc).isoformat(),
            "model": {
                "provider": model_provider,
                "id": model_id,
                "base_url": base_url,
            },
        }
        if params is not None:
            meta["params"] = params
        self._write_json("meta.json", meta)

    def write_rendered(
        self,
        system: str,
        task: str,
        model_config: dict | None = None,
        mcp_servers: dict | None = None,
    ) -> None:
        """Write rendered prompts to rendered/ before the run starts."""
        rendered = self.root / "rendered"
        rendered.mkdir(exist_ok=True)
        (rendered / "system.md").write_text(system, encoding="utf-8")
        (rendered / "task.md").write_text(task, encoding="utf-8")
        if model_config:
            (rendered / "model_config.json").write_text(
                json.dumps(model_config, indent=2), encoding="utf-8"
            )
        if mcp_servers:
            (rendered / "mcp_servers.json").write_text(
                json.dumps(mcp_servers, indent=2), encoding="utf-8"
            )

    # ── During-run writes ─────────────────────────────────────────────────────

    def append_event(self, event: dict) -> None:
        """Append a single PI RPC event to stream/pi_events.jsonl."""
        stream_dir = self.root / "stream"
        stream_dir.mkdir(exist_ok=True)
        with open(stream_dir / "pi_events.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(event) + "\n")

    def append_pipeline_event(self, event: dict) -> None:
        """Append a pipeline routing event to stream/pipeline_events.jsonl."""
        stream_dir = self.root / "stream"
        stream_dir.mkdir(exist_ok=True)
        with open(stream_dir / "pipeline_events.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(event) + "\n")

    # ── Post-run writes ───────────────────────────────────────────────────────

    def finalize(
        self,
        *,
        succeeded: bool,
        status: str,
        tokens: int,
        returncode: int,
        text: str,
        structured: dict | None = None,
    ) -> None:
        """Write outputs/ and result.json after PI exits."""
        outputs = self.root / "outputs"
        outputs.mkdir(exist_ok=True)
        (outputs / "response.txt").write_text(text, encoding="utf-8")
        if structured is not None:
            (outputs / "structured.json").write_text(
                json.dumps(structured, indent=2), encoding="utf-8"
            )

        result = {
            "succeeded": succeeded,
            "status": status,
            "tokens": tokens,
            "returncode": returncode,
            "finished_at": datetime.now(timezone.utc).isoformat(),
        }
        self._write_json("result.json", result)

        # Patch meta.json with the finished_at timestamp.
        meta_path = self.root / "meta.json"
        if meta_path.exists():
            meta = json.loads(meta_path.read_text())
            meta["finished_at"] = result["finished_at"]
            meta["result"] = {"succeeded": succeeded, "status": status, "tokens": tokens}
            self._write_json("meta.json", meta)

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _write_json(self, filename: str, data: dict) -> None:
        path = self.root / filename
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
