"""RT-7: the CLI stream reports cost, counts a message once, and ignores cache reads."""

from __future__ import annotations

import json

from factory.agents.backends._cli_stream import CliStreamAccumulator


def _assistant(message_id: str, usage: dict) -> str:
    return json.dumps({"type": "assistant", "message": {"id": message_id, "usage": usage, "content": []}})


def _result(**fields) -> str:
    return json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "ok", **fields})


def _finalize(*lines: str):
    acc = CliStreamAccumulator()
    for line in lines:
        acc.feed_line(line + "\n")
    return acc.finalize(returncode=0, stderr_lines=[])


def test_result_event_cost_is_recorded_on_the_run_result():
    result = _finalize(_result(total_cost_usd=0.0421, usage={"input_tokens": 10, "output_tokens": 5}))
    assert result.total_cost_usd == 0.0421


def test_missing_cost_stays_unknown_not_zero():
    assert _finalize(_result(usage={"input_tokens": 1})).total_cost_usd is None


def test_a_message_split_across_content_blocks_counts_once():
    usage = {"input_tokens": 100, "output_tokens": 20}
    result = _finalize(_assistant("msg_1", usage), _assistant("msg_1", usage), _assistant("msg_2", {"input_tokens": 5, "output_tokens": 5}))
    assert result.tokens == 130


def test_cache_reads_are_not_counted_as_tokens():
    usage = {"input_tokens": 10, "cache_creation_input_tokens": 20, "cache_read_input_tokens": 5000, "output_tokens": 7}
    assert _finalize(_assistant("msg_1", usage)).tokens == 37
    assert _finalize(_result(usage=usage)).tokens == 37


def test_only_a_refused_report_counts_as_a_rejected_tool_call():
    """A coder's failing test command was reported as the reason its report never arrived."""
    import json
    from factory.agents.backends._cli_stream import CliStreamAccumulator

    acc = CliStreamAccumulator()
    for tid, name in (("t1", "Bash"), ("t2", "mcp__factory_submit__submit_coder_report")):
        acc.feed_line(json.dumps({"type": "assistant", "message": {"id": tid, "content": [
            {"type": "tool_use", "id": tid, "name": name, "input": {}}]}}))
        acc.feed_line(json.dumps({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": tid, "is_error": True, "content": f"{name} failed"}]}}))
    assert acc.tool_validation_errors == ["mcp__factory_submit__submit_coder_report: mcp__factory_submit__submit_coder_report failed"]
