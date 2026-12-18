"""Sandbox package — tinyproxy egress allowlist rendering.

The per-run hardened sandbox envelope lives on `factory.agent_workspace`, which
reuses `factory.sandbox.egress_proxy` to render per-run allowlist files. See
AGENTS.md in this directory for the architectural rules.
"""

from __future__ import annotations
