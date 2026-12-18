-- 063: seed the hosted-key Claude provider the getting-started guide points at.
--
-- Vendor identity is allowed in this file and nowhere else in code: the provider row, its host and
-- its model ids are registry data. The key is a reference (secret://model_api_key); the value lives
-- in the worker's secrets file, never here.
--
-- Seeded INACTIVE on purpose: GET /secret-requirements lists every active provider's secret names, so
-- an active row would make `factory doctor` fail on every install that never sets MODEL_API_KEY.
-- `factory setup-model --provider claude-api <model>` activates it, which is the operator opting in.
-- ON CONFLICT DO NOTHING: an install that already has a claude-api row keeps it untouched.
INSERT INTO providers (id, display_name, agent_provider, base_url, env_vars, available_models, engines, is_default, is_active)
VALUES (
    'claude-api',
    'Claude API (hosted key)',
    'claude_code',
    'https://api.anthropic.com',
    '{"ANTHROPIC_API_KEY": "secret://model_api_key", "ANTHROPIC_BASE_URL": "https://api.anthropic.com", "CLAUDE_CODE_USE_API_KEY": "1"}'::jsonb,
    '[{"id": "claude-sonnet-5-5", "context_window": 200000}, {"id": "claude-haiku-5-5", "context_window": 200000}]'::jsonb,
    '{"cli": {"bin": "claude", "env_vars": {}}}'::jsonb,
    false,
    false
)
ON CONFLICT (id) DO NOTHING;
