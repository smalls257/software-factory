"""A pull request left by a failed run stops saying so once a later run finishes the work."""

from __future__ import annotations

import httpx
import pytest
import respx

from factory.github_client import GitHubClient
from factory.nodes.open_pull_request import _reopen_existing_pr

_API = "https://api.github.com/repos/o/r"


def _reuse(label_response: httpx.Response):
    pull = {"number": 9, "state": "open", "html_url": "https://github.com/o/r/pull/9"}
    respx.get(f"{_API}/pulls").mock(return_value=httpx.Response(200, json=[pull]))
    respx.patch(f"{_API}/pulls/9").mock(return_value=httpx.Response(200, json=pull))
    removal = respx.delete(f"{_API}/issues/9/labels/agent-failed").mock(return_value=label_response)
    return removal, _reopen_existing_pr(GitHubClient("t"), "o/r", "agent/x", "title", "body")


@respx.mock
@pytest.mark.parametrize("label_response", [httpx.Response(200, json=[]), httpx.Response(404)])
def test_the_failed_label_is_removed_and_may_be_absent(label_response):
    removal, result = _reuse(label_response)
    assert removal.called
    assert result["pr_number"] == 9


@respx.mock
def test_a_refused_removal_is_not_hidden():
    with pytest.raises(httpx.HTTPStatusError):
        _reuse(httpx.Response(403))
