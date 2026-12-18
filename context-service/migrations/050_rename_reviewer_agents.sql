-- Migration 050: carry the operator's model choice over to the renamed review agents.
--
-- `reviewer` became `pull_request_reviewer`, and ticket triage and risk scoring became agents
-- of their own (`ticket_triager`, `pull_request_risk_scorer`). A loop agent finds its model by
-- its own name here, so without these rows the new names would silently run on whatever the
-- worker's environment holds. `reviewer` is gone afterwards: nothing reads it, and an editable
-- setting with no effect misleads.
--
-- Re-runnable: a name that already has a profile keeps it.

WITH new_agents(role, display_name, description) AS (VALUES
    ('pull_request_reviewer', 'Pull request reviewer', 'Reviews pull requests against the project policies.'),
    ('ticket_triager', 'Ticket triager', 'Reads a ticket and proposes the scope of the work.'),
    ('pull_request_risk_scorer', 'Pull request risk scorer', 'Judges whether a diff needs a person to look at it.')
)
INSERT INTO agent_scoring_profiles (
    role, display_name, description, system_prompt, allowed_mcp_servers, model, max_tokens,
    timeout_seconds, is_active, trigger_config, provider_id)
SELECT n.role, n.display_name, n.description, '', old.allowed_mcp_servers, old.model, old.max_tokens,
       old.timeout_seconds, old.is_active, old.trigger_config, old.provider_id
FROM agent_scoring_profiles old CROSS JOIN new_agents n
WHERE old.role = 'reviewer'
ON CONFLICT (role) DO NOTHING;

DELETE FROM agent_scoring_profiles WHERE role = 'reviewer';
