"""PID 1's own environment is unreadable to a same-uid child, and an orphaned grandchild is reaped, not left a zombie."""
import os
import subprocess
import sys

_INIT = [sys.executable, "-m", "src.container_init"]
_READS_PARENT_ENVIRON = (
    "import os\n"
    "try: print(b'PLANTED_SECRET' in open(f'/proc/{os.getppid()}/environ', 'rb').read())\n"
    "except PermissionError: print('DENIED')\n"
)


def test_a_same_uid_child_cannot_read_its_inits_environment():
    out = subprocess.run([*_INIT, sys.executable, "-c", _READS_PARENT_ENVIRON], capture_output=True, text=True,
                         env={**os.environ, "PLANTED_SECRET": "1"})
    assert out.stdout.strip() == "DENIED", out.stderr


_ORPHANS_A_GRANDCHILD_THEN_COUNTS_ZOMBIES = (
    "import os, subprocess, sys, time\n"
    "subprocess.run([sys.executable, '-c', 'import subprocess; subprocess.Popen([\"sleep\", \"0.2\"])'])\n"
    "time.sleep(0.8)\n"
    "init = os.getppid()\n"
    "zombies = [p for p in os.listdir('/proc') if p.isdigit() and open(f'/proc/{p}/stat').read().rsplit(')', 1)[1].split()[:2] == ['Z', str(init)]]\n"
    "print(len(zombies))\n"
)


def test_an_orphaned_grandchild_is_reaped_while_the_service_runs():
    out = subprocess.run([*_INIT, sys.executable, "-c", _ORPHANS_A_GRANDCHILD_THEN_COUNTS_ZOMBIES], capture_output=True, text=True, timeout=30)
    assert out.stdout.strip() == "0", out.stderr


def test_the_service_started_by_the_init_is_dumpable_again_so_its_own_tools_keep_working():
    probe = "import ctypes; print(ctypes.CDLL(None).prctl(3, 0, 0, 0, 0))"
    assert subprocess.run([*_INIT, sys.executable, "-c", probe], capture_output=True, text=True).stdout.strip() == "1"
