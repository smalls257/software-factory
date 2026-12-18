#!/usr/bin/env python3
"""Prove `factory init` stops on native Windows with the WSL2 instructions and writes nothing.

Run on a real windows-latest runner, where sys.platform is genuinely win32; on any other host it
fails, because a check that passes where the refusal cannot trigger would be vacuous.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path


def main() -> int:
    with tempfile.TemporaryDirectory() as workdir:
        run = subprocess.run([sys.executable, "-m", "factory_sdk.cli", "init"],
                             cwd=workdir, capture_output=True, text=True)
        output = run.stdout + run.stderr
        wrote = sorted(p.name for p in Path(workdir).iterdir())
    if run.returncode == 0 or "WSL2" not in output or wrote:
        print(f"factory init did not refuse native Windows: exit={run.returncode} wrote={wrote}\n{output}",
              file=sys.stderr)
        return 1
    print("factory init refused native Windows and pointed at WSL2")
    return 0


if __name__ == "__main__":
    sys.exit(main())
