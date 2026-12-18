-- The intake blueprint (idea -> product brief -> per-epic tech briefs -> tasks) is gone, and no catalog
-- node or loop version reads or writes these fields. project_id and conversation_id were described as
-- intake run state; run_agents.py takes them as plain parameters, not state fields.
DELETE FROM state_fields
WHERE name IN (
    'idea_text', 'product_brief', 'epic_id', 'tech_brief', 'tech_briefs',
    'task_ids', 'jira_keys', 'advanced_at', 'project_id', 'conversation_id'
);
