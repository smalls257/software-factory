-- 058: a provider declares which engines serve it (design D3).
--
-- engines is {"<engine id>": {"env_vars": {...}, ...}}. An engine absent from the map
-- means the provider does not serve it, and pin cut refuses the run instead of
-- guessing. The legacy agent_provider column stays; it only seeds the backfill below.
--
-- Vendor identity is allowed in this file and nowhere else in code: the built-in CLI
-- provider row and the binary name its engine block carries live here, as registry
-- data, so no Python or Dockerfile has to name them.

ALTER TABLE providers
    ADD COLUMN IF NOT EXISTS engines JSONB NOT NULL DEFAULT '{}'::jsonb;

-- The built-in CLI provider moves out of seed_providers.py. Insert it when missing, or
-- upgrade the untouched placeholder migration 005 created, exactly once; an operator's
-- edits are never overwritten.
INSERT INTO providers (id, display_name, agent_provider, base_url, env_vars, available_models, is_default, is_active)
VALUES (
    'claude-code',
    'Local & Codespace CLI (Enterprise SSO)',
    'claude_code',
    'http://host.docker.internal:8099',
    '{"FACTORY_AUTH_MODE": "ambient_sso"}'::jsonb,
    '[{"id": "sonnet", "context_window": 200000}, {"id": "opus", "context_window": 200000}, {"id": "haiku", "context_window": 200000}]'::jsonb,
    false,
    true
)
ON CONFLICT (id) DO UPDATE SET
    display_name     = EXCLUDED.display_name,
    agent_provider   = EXCLUDED.agent_provider,
    base_url         = EXCLUDED.base_url,
    env_vars         = EXCLUDED.env_vars,
    available_models = EXCLUDED.available_models,
    updated_at       = now()
WHERE providers.agent_provider = 'claude-code'
  AND providers.base_url IS NULL
  AND providers.env_vars = '{}'::jsonb;

-- Backfill, guarded by engines = '{}' so a re-run never overwrites an operator's blocks.
-- Rows whose agent_provider is one of the two CLI spellings serve the cli engine.
UPDATE providers
SET engines = jsonb_build_object('cli', jsonb_build_object('env_vars', '{}'::jsonb, 'bin', 'claude'))
WHERE engines = '{}'::jsonb
  AND agent_provider IN ('claude_code', 'claude-code');

-- Every other row serves pi, under the wire family its agent_provider already named.
UPDATE providers
SET engines = jsonb_build_object('pi', jsonb_build_object('env_vars', '{}'::jsonb, 'provider_family', agent_provider))
WHERE engines = '{}'::jsonb
  AND agent_provider NOT IN ('claude_code', 'claude-code');
