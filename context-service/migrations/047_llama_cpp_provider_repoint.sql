-- Migration 047: repoint the local provider registry from the LM Studio server
-- to the llama.cpp server that replaced it.
--
-- WHY: the operator replaced LM Studio with llama.cpp on the model host on
-- 2026-08-31, moving the OpenAI-compatible endpoint from port 1234 to 8081.
-- Three independent registry facts went stale at once, and each one fails in a
-- different place, so fixing only the obvious one leaves the pipeline dead:
--
--   1. base_url / env_vars point at :1234, where nothing listens. Every agent
--      turn fails at connect.
--   2. available_models and agent_scoring_profiles.model carry LM Studio slugs
--      ("qwen/qwen3.6-35b-a3b", "google/gemma-4-31b"). llama.cpp's router
--      serves the same weights under file-derived ids and its models expose
--      EMPTY aliases, so a slug that LM Studio resolved is a hard 404 here.
--   3. catalog_nodes.defaults.model carries the same stale slugs — and per
--      migration 043, catalog_nodes is the side of the merge that WINS at
--      runtime (factory/nodes/_shared.py::resolve_model_binding merges it
--      last). Repointing agent_scoring_profiles alone would look correct in
--      the registry and change nothing about what executes.
--
-- PORT-ONLY REWRITE, NOT A HARDCODED HOST: migration 034 deliberately removed
-- the personal-rig hostname from committed seed data and made the registry the
-- authoritative seam for the endpoint. Writing a literal URL here would undo
-- that. This migration therefore rewrites only the :1234 port component and
-- preserves whatever host the operator set, so it is correct on any deployment
-- that was pointed at an LM Studio server and is a no-op on any that was not.
--
-- ONE-SHOT GUARD: src/main.py::_apply_migrations re-executes every migration
-- file on every service startup (there is no ledger). Unconditional UPDATEs
-- would revert an operator's later registry edits on every restart — the exact
-- hazard 034 documented. This migration records itself in migration_markers
-- and runs its UPDATEs exactly once per database.

CREATE TABLE IF NOT EXISTS migration_markers (
    migration  TEXT PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM migration_markers
               WHERE migration = '047_llama_cpp_provider_repoint') THEN
        RETURN;
    END IF;

    -- 1. Endpoint: :1234 -> :8081, host preserved.
    UPDATE providers
       SET base_url = regexp_replace(base_url, ':1234(/|$)', ':8081\1'),
           env_vars = jsonb_strip_nulls(
               env_vars
               || jsonb_build_object(
                      'OPENAI_HOST',
                      regexp_replace(env_vars->>'OPENAI_HOST', ':1234(/|$)', ':8081\1'),
                      'OPENAI_BASE_URL',
                      regexp_replace(env_vars->>'OPENAI_BASE_URL', ':1234(/|$)', ':8081\1'))
           )
     WHERE id IN ('local-llama', 'local-lm')
       AND (base_url LIKE '%:1234%' OR env_vars->>'OPENAI_BASE_URL' LIKE '%:1234%');

    -- The key is a placeholder either way (llama.cpp does not authenticate),
    -- but "lm-studio" now names a server that is gone. Say what is true.
    UPDATE providers
       SET env_vars = env_vars || '{"OPENAI_API_KEY": "local"}'::jsonb
     WHERE id = 'local-lm'
       AND env_vars->>'OPENAI_API_KEY' = 'lm-studio';

    -- 2. Catalogue the ids the llama.cpp router actually serves. Enumerated
    -- from GET /v1/models on 2026-08-31; ids are file-derived and exact,
    -- because empty aliases mean nothing else resolves.
    UPDATE providers
       SET available_models = (
               SELECT jsonb_agg(jsonb_build_object('id', id, 'context_window', 131072))
                 FROM unnest(ARRAY[
                     'Muse-Glimmer-30B-KQuant-17GB-Q4_K_M',
                     'Nemotron-3-Nano-30B-A3B-UD-IQ2_M',
                     'Qwen3-32B-UD-Q4_K_XL',
                     'Qwen3-Coder-Next-UD-Q4_K_XL',
                     'Qwen3-Embedding-8B-Q8_0',
                     'Qwen3.5-27B.Q4_K_S',
                     'Qwen3.5-Opus-27B.Q6_K',
                     'Qwen3.6-35B-A3B-Q6_K',
                     'Qwen3.8-27B-Q6_K',
                     'embeddinggemma-300M-F32',
                     'embeddinggemma-300M-Q8_0',
                     'gemma-4-26B-A4B-it-Q6_K',
                     'gemma-4-31B-it-Q6_K',
                     'gemma-4-31B-it-QAT-Q4_0',
                     'gemma-4-E4B-it-Q8_0',
                     'glm-4.7-flash-claude-4.5-opus.q6_k',
                     'gpt-oss-120b-UD-Q6_K_XL-00001-of-00002',
                     'gpt-oss-120b-UD-Q6_K_XL-00002-of-00002',
                     'gpt-oss-20b-UD-Q6_K_XL'
                 ]) AS id)
     WHERE id IN ('local-llama', 'local-lm');

    -- 3. Role bindings. qwen3.6-35b-a3b is the same weights under a new id.
    UPDATE agent_scoring_profiles
       SET model = 'Qwen3.6-35B-A3B-Q6_K'
     WHERE model = 'qwen/qwen3.6-35b-a3b';

    UPDATE agent_scoring_profiles
       SET model = 'Qwen3-Coder-Next-UD-Q4_K_XL'
     WHERE model = 'qwen3-coder-next-opus-4.6-reasoning-distilled';

    -- Seven conversation roles were bound to provider local-llama while naming
    -- a hosted model the local server has never served — a binding that could
    -- only ever 404. Point them at the same local model their siblings use.
    UPDATE agent_scoring_profiles
       SET model = 'Qwen3.6-35B-A3B-Q6_K'
     WHERE provider_id = 'local-llama'
       AND model NOT IN ('Qwen3.6-35B-A3B-Q6_K', 'Qwen3-Coder-Next-UD-Q4_K_XL');

    -- 4. The winning side of the merge (043).
    UPDATE catalog_nodes
       SET defaults = jsonb_set(defaults, '{model}', '"Qwen3.6-35B-A3B-Q6_K"'::jsonb)
     WHERE defaults->>'model' = 'qwen/qwen3.6-35b-a3b';

    INSERT INTO migration_markers (migration)
    VALUES ('047_llama_cpp_provider_repoint');
END $$;
