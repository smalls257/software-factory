-- Migration 028: Add LM Studio provider (OpenAI-compatible, local)
INSERT INTO providers (id, display_name, agent_provider, base_url, env_vars, available_models, is_default)
VALUES (
    'local-lm',
    'Local LM (LM Studio)',
    'openai',
    'http://host.docker.internal:1234',
    '{"OPENAI_HOST": "http://host.docker.internal:1234", "OPENAI_API_KEY": "lm-studio"}',
    '[]',
    false
)
ON CONFLICT (id) DO NOTHING;
