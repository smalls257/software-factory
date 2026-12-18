"""Tracker #76 — the four honest failure categories.

Single source of truth for the category strings a failure site may set on
`FactoryState.error_category` (or, on the C# side, the mirrored constants in
`FailureCategory.cs`). A category exists here only because a real producer
sets it from evidence it actually holds at the point of failure — this module does
not grant permission to invent a fifth value or default to one when no
producer applies. Sites that cannot honestly classify their own failure must
leave `error_category` unset rather than reach for one of these.
"""

from __future__ import annotations

INFRA = "infra"
AGENT_CAPABILITY = "agent-capability"
HUMAN_GATE_EXHAUSTED = "human-gate-exhausted"
UNKNOWN = "unknown"
