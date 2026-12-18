"""PI stdin side: send the RPC command stream, then close stdin and kill after a grace period."""

from __future__ import annotations

import json
import os

import anyio

from factory.agents.backends import _pi_survivors
from factory.agents.backends._pi_events import (
    _EVENT_TRACE,
)
from factory.agents.backends._pi_process import (
    _kill_proc_tree,
)
from factory.agents.backends._pi_survivors import (
    _log_surviving_children,
)
from factory.agents.backends._pi_logging import logger


async def _send_stdin(stdin, commands: list[dict], set_model_acked: anyio.Event | None = None) -> None:
    """Write JSONL commands; leave stdin open for the output-file watchdog to close.

    If a set_model command is present, waits for PI to acknowledge it before
    sending the prompt so the correct model is active before the LLM call starts.

    Stdin must stay open while the LLM is generating — closing it aborts the
    in-flight request. The _stdin_watchdog task closes it once the extension
    writes its output file, at which point PI can process ctx.shutdown() and exit.
    """
    try:
        for cmd in commands:
            logger.debug("pi stdin: %s", json.dumps(cmd)[:200])
            await stdin.send((json.dumps(cmd) + "\n").encode())
            if hasattr(stdin, "flush"):
                await stdin.flush()
            if cmd.get("type") == "set_model" and set_model_acked is not None:
                with anyio.fail_after(10):
                    await set_model_acked.wait()
    except TimeoutError:
        logger.error("set_model ACK not received within 10s — aborting (prompt not sent)")
        raise
    except (OSError, anyio.BrokenResourceError, anyio.ClosedResourceError):
        pass


async def _stdin_watchdog(stdin, output_file: str | None, state: dict, proc=None) -> None:
    """Close stdin once the LLM call is finished so PI can shut down cleanly.

    PI aborts the in-flight LLM request when stdin closes, so we cannot close
    early. We also cannot leave stdin open forever — PI waits for stdin EOF to
    process ctx.shutdown(), without which _pipe_stdout never sees EOF and the
    worker deadlocks.

    Completion signals (checked together, not exclusively):
      * output_file exists — extension wrote its result before ctx.shutdown().
      * state is "completed" or "error" — _pipe_stdout saw agent_end / error.
    Both are checked every tick so that a finished-but-no-file scenario (extension
    error, malformed LLM output) still unblocks instead of polling for 30 minutes.

    After closing stdin, if the process doesn't exit within
    _pi_survivors.PI_STDIN_CLOSE_GRACE_SECONDS it is killed. This handles the case where
    the extension never called ctx.shutdown().
    """
    def _done() -> bool:
        if output_file and os.path.exists(output_file):
            return True
        return state.get("status") in ("completed", "error")

    while not _done():
        await anyio.sleep(0.25)
    if _EVENT_TRACE:
        logger.info(
            "PI stdin watchdog: run complete (status=%s, output_file_written=%s) "
            "— closing stdin", state.get("status"),
            bool(output_file and os.path.exists(output_file)),
        )
    try:
        await stdin.aclose()
    except (OSError, anyio.BrokenResourceError, anyio.ClosedResourceError) as exc:
        if _EVENT_TRACE:
            logger.warning("PI stdin watchdog: stdin.aclose() failed (%s)", type(exc).__name__)

    if proc is not None and proc.returncode is None:
        if _EVENT_TRACE:
            # Task #119: two runs of the same task, same image — one exits 0,
            # one is SIGKILLed here ~5s later with nothing logged in between.
            # post_submit_abort_sent tells the next occurrence whether our
            # abort RPC command was even sent before this wait began, so a
            # silent gap can be narrowed to "abort never sent" vs. "abort
            # sent but pi didn't act on it before the kill."
            logger.info(
                "PI stdin watchdog: stdin closed, waiting up to %ds for pi to exit "
                "(post_submit_abort_sent=%s)",
                _pi_survivors.PI_STDIN_CLOSE_GRACE_SECONDS, state.get("post_submit_abort_sent", False),
            )
        await anyio.sleep(_pi_survivors.PI_STDIN_CLOSE_GRACE_SECONDS)
        if proc.returncode is None:
            _log_surviving_children(proc.pid)
            _kill_proc_tree(proc.pid)
            # A run whose submit was accepted is finished: the kill only clears what stays alive after
            # it (the adapter's MCP server keeps pi up past stdin close). The report on disk decides.
            state["killed_after_accepted_submit"] = bool(state.get("post_submit_abort_sent"))
