import pytest

from kit_build.manifest import required_actions


def loop_needing(*refs):
    return {"graph": {"nodes": list(refs)}}


def test_two_loops_needing_the_same_action_version_agree():
    loops = [loop_needing("action:open_pull_request@1"), loop_needing("agent:coder@2", "action:open_pull_request@1")]
    assert required_actions(loops) == {"open_pull_request": 1}


def test_conflicting_action_versions_raise():
    loops = [loop_needing("action:open_pull_request@1"), loop_needing({"ref": "action:open_pull_request@2"})]
    with pytest.raises(ValueError, match="open_pull_request"):
        required_actions(loops)
