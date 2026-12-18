-- Migration 005: DB-driven provider registry
-- Providers define how the agent backend is invoked (provider id, env vars, available models).
-- Agent profiles reference a provider via FK. This file seeded 'claude-code'
-- as the default; migration 033 supersedes that — the effective default is
-- now 'local-llama'. Do not edit the seed statements below (applied history).

CREATE TABLE IF NOT EXISTS providers (
    id               TEXT PRIMARY KEY,
    display_name     TEXT NOT NULL,
    agent_provider   TEXT NOT NULL,          -- provider family passed to the agent runtime (pi)
    base_url         TEXT,                   -- informational / shown in UI
    env_vars         JSONB NOT NULL DEFAULT '{}',   -- injected into subprocess env
    available_models JSONB NOT NULL DEFAULT '[]',   -- list of model name strings for UI
    is_default       BOOLEAN NOT NULL DEFAULT false,
    is_active        BOOLEAN NOT NULL DEFAULT true,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Ensure only one default at a time (partial unique index)
CREATE UNIQUE INDEX IF NOT EXISTS providers_single_default
    ON providers (is_default) WHERE is_default = true;

-- Seed the built-in Claude Code CLI provider (default)
INSERT INTO providers (id, display_name, agent_provider, available_models, is_default)
VALUES (
    'claude-code',
    'Claude (Code CLI)',
    'claude-code',
    '["sonnet", "opus", "haiku"]',
    true
)
ON CONFLICT (id) DO NOTHING;

-- Seed the local llama.cpp provider (OpenAI-compatible)
INSERT INTO providers (id, display_name, agent_provider, base_url, env_vars, available_models, is_default)
VALUES (
    'local-llama',
    'Local Llama (llama.cpp)',
    'openai',
    'http://localhost:8089',
    '{"OPENAI_HOST": "http://localhost:8089", "OPENAI_BASE_URL": "http://localhost:8089/v1", "OPENAI_API_KEY": "local", "PI_PROVIDER": "local"}',
    '["gpt-oss-120b-UD-Q6_K_XL-00001-of-00002"]',
    false
)
ON CONFLICT (id) DO NOTHING;

-- Add provider FK to agent profiles (nullable so old rows stay valid)
ALTER TABLE agent_scoring_profiles
    ADD COLUMN IF NOT EXISTS provider_id TEXT REFERENCES providers(id);

-- Point all existing profiles at claude-code
UPDATE agent_scoring_profiles
SET provider_id = 'claude-code'
WHERE provider_id IS NULL;
