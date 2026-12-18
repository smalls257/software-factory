"""F-06: once the service marks itself non-dumpable, a same-uid child cannot read its /proc/<ppid>/environ."""
import os
import subprocess
import sys

import pytest


_PROBE = (
    "import os, subprocess, sys\n"
    "from src.mcp_stdio_policy import hide_service_secrets_from_children\n"
    "if sys.argv[1] == 'hide': hide_service_secrets_from_children()\n"
    "child = \"import os\\ntry: print(b'PLANTED_SECRET' in open(f'/proc/{os.getppid()}/environ', 'rb').read())\\nexcept PermissionError: print('DENIED')\"\n"
    "print(subprocess.run([sys.executable, '-c', child], capture_output=True, text=True).stdout.strip())\n"
)


@pytest.mark.parametrize("mode,child_reads_secret", [("nohide", "True"), ("hide", "DENIED")])
def test_a_same_uid_child_cannot_read_the_service_environ_once_it_is_hidden(mode, child_reads_secret):
    out = subprocess.run([sys.executable, "-c", _PROBE, mode], capture_output=True, text=True, env={**os.environ, "PLANTED_SECRET": "1"})
    assert out.stdout.strip() == child_reads_secret, out.stderr
