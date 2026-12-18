import os, time
from pathlib import Path
from factory.retention.tmpdir import prune_tmpdirs


def test_prune_removes_old_tmpdirs_and_leaves_fresh(tmp_path):
    old_dir = tmp_path / "factory-OLD"
    fresh_dir = tmp_path / "factory-FRESH"
    unrelated = tmp_path / "something-else"
    for d in (old_dir, fresh_dir, unrelated):
        d.mkdir()

    old_time = time.time() - (48 * 3600)
    os.utime(old_dir, (old_time, old_time))

    removed = prune_tmpdirs(roots=[str(tmp_path)], hours=24, prefix="factory-")
    assert removed == 1
    assert not old_dir.exists()
    assert fresh_dir.exists()
    assert unrelated.exists()
