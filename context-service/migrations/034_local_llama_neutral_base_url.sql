-- Migration 034: Neutralize the personal llama-box URL in the local-llama provider row.
--
-- WHY: 005_providers.sql and 032 once seeded base_url and env_vars OPENAI_HOST /
-- OPENAI_BASE_URL with a personal LAN hostname (a developer rig) that does not belong in
-- committed seed data. Their seeds are now neutral, but databases bootstrapped earlier still
-- hold the old value (005 inserts with ON CONFLICT DO NOTHING), so this migration repoints
-- those rows fix-forward.
--
-- The committed default becomes http://localhost:8089. Operators point the
-- provider at their real endpoint AFTER this migration runs, via the providers
-- registry (dashboard provider manager, or PUT /providers/local-llama).
-- Provider env_vars are injected into agent subprocesses from this DB row —
-- not from the top-level .env — so the registry is the authoritative seam.
--
-- ONE-SHOT GUARD: src/main.py::_apply_migrations re-executes every migration
-- file on every service startup (there is no ledger). An unconditional UPDATE
-- here would silently revert an operator's registry-set endpoint on every
-- restart. This migration therefore records itself in migration_markers and
-- performs its UPDATE exactly once per database. Later one-shot supersede
-- migrations (e.g. 033/WS6) may reuse the same table.

CREATE TABLE IF NOT EXISTS migration_markers (
    migration  TEXT PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM migration_markers
               WHERE migration = '034_local_llama_neutral_base_url') THEN
        RETURN;
    END IF;

    -- env_vars || overwrites only the two URL keys; OPENAI_API_KEY, PI_PROVIDER,
    -- and any operator-added keys are preserved (shape after 005+032 is exactly:
    -- OPENAI_HOST, OPENAI_BASE_URL, OPENAI_API_KEY='local', PI_PROVIDER='local').
    UPDATE providers
    SET base_url   = 'http://localhost:8089',
        env_vars   = env_vars || jsonb_build_object(
                         'OPENAI_HOST',     'http://localhost:8089',
                         'OPENAI_BASE_URL', 'http://localhost:8089/v1'
                     ),
        updated_at = now()
    WHERE id = 'local-llama';

    INSERT INTO migration_markers (migration)
    VALUES ('034_local_llama_neutral_base_url');
END $$;
