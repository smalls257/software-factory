from __future__ import annotations

import inspect
from unittest.mock import MagicMock, patch

from factory.state import FactoryState


def _make_state(**kwargs) -> FactoryState:
    defaults = dict(
        task="fix the bug",
        repo="owner/repo",
        workspace="/nonexistent",
        branch="agent/fix",
        attempt=3,
        error="build failed",
    )
    return FactoryState(**{**defaults, **kwargs})


def test_escalate_node_accepts_single_state_arg():
    """publish_failed_work_node declares a single (state) signature."""
    from factory.nodes.publish_failed_work import publish_failed_work_node
    params = list(inspect.signature(publish_failed_work_node).parameters.values())
    positional = [
        p for p in params
        if p.kind in (
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
        )
    ]
    assert len(positional) == 1, "publish_failed_work_node must accept (state)"


def test_escalate_node_returns_factory_state():
    """publish_failed_work_node returns a FactoryState, not a dict patch."""
    from factory.nodes.publish_failed_work import publish_failed_work_node
    state = _make_state(workspace="/nonexistent")
    with patch("factory.nodes.publish_failed_work.get_installation_token", return_value="tok"), \
         patch("factory.nodes.publish_failed_work.httpx.post") as mock_post, \
         patch("factory.nodes.publish_failed_work.httpx.get"), \
         patch("factory.nodes.publish_failed_work.os.path.isdir", return_value=False):
        mock_post.return_value = MagicMock(status_code=201, json=lambda: {"number": 42}, raise_for_status=lambda: None)
        result = publish_failed_work_node(state)
    assert isinstance(result, FactoryState)
    assert result.status.value == "failed"


def test_escalate_node_skips_git_when_workspace_missing():
    """Node completes and returns failed state even when workspace directory does not exist."""
    from factory.nodes.publish_failed_work import publish_failed_work_node
    state = _make_state(workspace="/definitely/does/not/exist")
    with patch("factory.nodes.publish_failed_work.get_installation_token", return_value="tok"), \
         patch("factory.nodes.publish_failed_work.httpx.post") as mock_post:
        mock_post.return_value = MagicMock(status_code=201, json=lambda: {"number": 9}, raise_for_status=lambda: None)
        result = publish_failed_work_node(state)
    assert isinstance(result, FactoryState)
    assert result.status.value == "failed"
