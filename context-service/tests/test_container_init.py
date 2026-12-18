"""The container's PID 1 runs the service, relays its stop signal, and hands back its exit code.

Violation prevented: Infected Core. This init exists so PID 1 (which holds the container environment) is not a
dumpable process; these tests pin that it is still a working init, so replacing docker-init costs nothing.
"""
import signal
import subprocess
import sys

_INIT = [sys.executable, "-m", "src.container_init"]


def test_the_childs_exit_code_is_the_containers_exit_code():
    assert subprocess.run([*_INIT, sys.executable, "-c", "raise SystemExit(7)"]).returncode == 7


def test_a_command_that_cannot_start_fails_loudly_instead_of_exiting_zero():
    assert subprocess.run([*_INIT, "no-such-command-anywhere"], capture_output=True).returncode != 0


def test_the_stop_signal_reaches_the_service_and_its_exit_code_comes_back():
    child = "import signal, sys, time\nsignal.signal(signal.SIGTERM, lambda *_: sys.exit(42))\nprint('ready', flush=True)\ntime.sleep(30)"
    init = subprocess.Popen([*_INIT, sys.executable, "-c", child], stdout=subprocess.PIPE, text=True)
    assert init.stdout.readline().strip() == "ready"
    init.send_signal(signal.SIGTERM)
    assert init.wait(timeout=10) == 42
