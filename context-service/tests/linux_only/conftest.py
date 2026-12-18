"""Tests here need a Linux kernel feature (/proc/<pid>/environ). They are not collected elsewhere, which a skip would
report as skipped and trip the suite's zero-skip floor; CI runs on Linux, so they do run there."""
import sys

collect_ignore_glob = [] if sys.platform.startswith("linux") else ["test_*.py"]
