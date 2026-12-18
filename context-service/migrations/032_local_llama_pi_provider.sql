-- Migration 032: Fix local-llama provider env_vars so PI can route at the host's models.json.
--
-- The terminal session launches PI with `--provider <name>` where <name> resolves
-- from env_vars["PI_PROVIDER"] when present, otherwise from a mapping of agent_provider.
-- For agent_provider='openai' the mapping returns "openai" — but PI's models.json
-- (mounted from the user's host) typically registers a custom provider named "local",
-- not "openai". Without PI_PROVIDER, PI falls back to its built-in openai provider
-- and hits api.openai.com directly, causing 401 errors.
--
-- This migration ensures local-llama injects PI_PROVIDER='local' and that
-- OPENAI_BASE_URL ends with /v1 so PI's HTTP client targets the right endpoint.

UPDATE providers
SET env_vars = COALESCE(env_vars, '{}'::jsonb)
    || jsonb_build_object(
        'PI_PROVIDER', 'local',
        'OPENAI_BASE_URL',
        CASE
            WHEN env_vars ->> 'OPENAI_BASE_URL' IS NULL THEN 'http://localhost:8089/v1'
            WHEN env_vars ->> 'OPENAI_BASE_URL' LIKE '%/v1' THEN env_vars ->> 'OPENAI_BASE_URL'
            ELSE rtrim(env_vars ->> 'OPENAI_BASE_URL', '/') || '/v1'
        END
    )
WHERE id = 'local-llama';
