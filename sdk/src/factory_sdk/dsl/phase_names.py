"""Canonical phase names used by walker-driven loops.

Mirror of phase names declared in C# PhaseConfig.Name. The walker matches
gate signals by PhaseName.Value (raw string on the wire) — these constants
keep Python loop builders aligned with the C# side.
"""

INTAKE = "Intake"
ARCHITECTURE = "Architecture"
EXECUTING = "Executing"
COMPLETE = "Complete"
