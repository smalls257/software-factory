-- Migration 055: remove the Project Lead / Intake / Architect chat agents.
--
-- Design now happens outside the factory, as issues that are already written, so the three
-- conversational agents (seeded by 002, 003, 007 and rewritten by 008-010) have no caller. Their
-- role-config rows would otherwise stay editable in the Registry while nothing reads them.
-- The `intake_tools` server was the tool set of the intake agent alone, and `intake_tasks` was
-- written only by the retired intake pipeline; nothing reads or writes either any more.
--
-- Re-runnable: every statement is a no-op once the rows and the table are gone.

DELETE FROM agent_scoring_profiles WHERE role IN ('project_lead', 'intake', 'architect');

DELETE FROM mcp_servers WHERE name = 'intake_tools';

DROP TABLE IF EXISTS intake_tasks;
