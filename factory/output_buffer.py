import os
import time
import threading
import requests
import logging
from typing import Callable, List, Dict, Optional

from factory._orchestrator_auth import auth_headers

logger = logging.getLogger(__name__)

class OutputBuffer:
    def __init__(
        self, run_id: str, node: str = "", api_base_url: Optional[str] = None, cycle_number: Optional[int] = None,
    ) -> None:
        self.run_id = run_id
        self.node = node
        self.cycle_number = cycle_number
        self.api_base_url = api_base_url or os.environ.get("FACTORY_API_URL", "http://localhost:5085")
        self.buffer: List[Dict] = []
        self.seq = 0
        self.lock = threading.Lock()
        self.closed = False
        self._close_hooks: List[Callable[[], None]] = []
        self.last_flush = time.time()
        
        self.thread = threading.Thread(target=self._flush_loop, daemon=True)
        self.thread.start()

    def write(self, content: str, stream: str = "stdout") -> None:
        with self.lock:
            self.seq += 1
            self.buffer.append({
                "seq": self.seq,
                "stream": stream,
                "content": content,
                "node": self.node,
                "cycle_number": self.cycle_number,
            })

    def _flush_loop(self) -> None:
        while not self.closed:
            time.sleep(0.1)
            should_flush = False
            with self.lock:
                if len(self.buffer) >= 50 or (len(self.buffer) > 0 and time.time() - self.last_flush >= 0.5):
                    should_flush = True
            if should_flush:
                self.flush()

    def flush(self) -> None:
        with self.lock:
            if not self.buffer:
                return
            chunks_to_send = list(self.buffer)
            self.buffer = []
            self.last_flush = time.time()

        # Output flushing is best-effort streaming telemetry: a transient
        # network failure must not crash the worker thread. Programming
        # errors elsewhere should still propagate, so catch only request
        # failures here.
        try:
            url = f"{self.api_base_url.rstrip('/')}/api/runs/{self.run_id}/output"
            resp = requests.post(url, json={"chunks": chunks_to_send}, timeout=5, headers=auth_headers())
            resp.raise_for_status()
        except requests.RequestException as e:
            logger.warning("Failed to flush output buffer: %s", e)
            with self.lock:
                self.buffer = chunks_to_send + self.buffer

    def add_close_hook(self, hook: Callable[[], None]) -> None:
        """Run `hook` at close, before the final flush, so partial lines are not lost."""
        self._close_hooks.append(hook)

    def close(self) -> None:
        for hook in self._close_hooks:
            hook()
        self.closed = True
        self.thread.join(timeout=2.0)
        self.flush()
