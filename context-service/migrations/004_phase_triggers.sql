-- Migration 004: Add phase-change triggers for auto-handoff between agents
UPDATE agent_scoring_profiles
SET trigger_config = trigger_config || '{"on_phase_architecture": true}'::jsonb
WHERE role = 'architect';

UPDATE agent_scoring_profiles
SET trigger_config = trigger_config || '{"on_phase_executing": true}'::jsonb
WHERE role = 'project_lead';
