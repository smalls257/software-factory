"""The one module inside factory.composition permitted to cross into the cycle runner.

Capped at CC <= 5 / <= 60 lines by SF-SEAM-R002 (scripts/gates/check_seam_caps.py).
"""

from factory.cycle_runner import run_claimed_cycle

__all__ = ["run_claimed_cycle"]
