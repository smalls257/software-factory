"""Canonical phase signal names buffered by the walker.

Mirror of orchestrator/src/FactoryOrchestrator.Core/Loops/PhaseSignalNames.cs.
New signals add their name here AND in the C# constants — both names must
stay in sync because they cross the Temporal payload boundary.
"""

REQUIREMENTS_COMPLETE = "requirements_complete"
ARCHITECTURE_COMPLETE = "architecture_complete"
ALL_PHASES_COMPLETE = "all_phases_complete"
NO_CRITICAL_ISSUES_CHECK = "no_critical_issues_check"
DEPLOY_HEALTH_CHECK = "deploy_health_check"
REPORT_COLLECTED = "report_collected"
