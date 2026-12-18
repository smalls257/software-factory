-- Migration 003: Extend agent_scoring_profiles into full role definitions
ALTER TABLE agent_scoring_profiles
  ADD COLUMN IF NOT EXISTS system_prompt TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS allowed_mcp_servers JSONB NOT NULL DEFAULT '[]'::jsonb,
  ADD COLUMN IF NOT EXISTS model TEXT NOT NULL DEFAULT 'claude-sonnet-4-6',
  ADD COLUMN IF NOT EXISTS max_tokens INTEGER NOT NULL DEFAULT 16384,
  ADD COLUMN IF NOT EXISTS timeout_seconds INTEGER NOT NULL DEFAULT 180,
  ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT true,
  ADD COLUMN IF NOT EXISTS trigger_config JSONB NOT NULL DEFAULT '{}'::jsonb;

-- Update existing seeds with sensible trigger configs
UPDATE agent_scoring_profiles
SET trigger_config = '{"on_task_completed": true, "on_task_failed": true}'::jsonb
WHERE role = 'project_lead';

UPDATE agent_scoring_profiles
SET trigger_config = '{"on_pr_opened": true}'::jsonb
WHERE role = 'architect';
