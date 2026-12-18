-- Migration 033: Make local-llama the default provider (supersedes the 005 seed).
--
-- The settled product identity is provider-agnostic in code — no vendor is
-- hardcoded as the application default (a vendor literal as a default is a
-- Silent Fallback: an operator who never chose a provider silently gets one).
-- 005 seeded claude-code as is_default and 005/007 pointed every profile at
-- it (which agent_env_overrides maps to PI_PROVIDER=anthropic). This
-- migration flips the default and repoints profiles. claude-code stays
-- is_active = true — a selectable provider in the pluggable registry, no
-- longer the default. Vendor names remain fine here: this file is data
-- (migration), not application code.
--
-- ONE-SHOT: src/main.py::_apply_migrations re-executes every migrations/*.sql
-- on every startup (no migration ledger). Bare UPDATEs here would silently
-- revert operator provider choices on each restart, so the flip is gated on a
-- marker row and applied exactly once per database. WS5 migration 034 creates
-- the same marker table with identical DDL (column `migration`, not `name`);
-- either ordering is safe since both use CREATE TABLE IF NOT EXISTS.
--
-- Statement order inside the DO block matters: providers_single_default
-- (005:19) is a non-deferred partial unique index, so claude-code must lose
-- is_default before local-llama gains it.

CREATE TABLE IF NOT EXISTS migration_markers (
    migration  TEXT PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM migration_markers
               WHERE migration = '033_default_provider_local_llama') THEN
        RETURN;
    END IF;

    -- Never leave the registry with zero defaults: if the local-llama row is
    -- missing (operator deleted it), skip loudly and retry on the next boot
    -- rather than half-apply.
    IF NOT EXISTS (SELECT 1 FROM providers WHERE id = 'local-llama') THEN
        RAISE WARNING 'migration 033 skipped: local-llama provider row missing';
        RETURN;
    END IF;

    UPDATE providers SET is_default = false, updated_at = now()
    WHERE id = 'claude-code' AND is_default = true;

    UPDATE providers SET is_default = true, updated_at = now()
    WHERE id = 'local-llama'
      AND NOT EXISTS (SELECT 1 FROM providers WHERE is_default = true);

    -- Behaviorally load-bearing: repoint profiles (incl. the intake row seeded
    -- by 007:58) so agent_env_overrides resolves PI_PROVIDER from local-llama
    -- (openai/local) instead of claude-code (anthropic). The IS NULL branch
    -- covers pre-005 legacy rows.
    UPDATE agent_scoring_profiles
    SET provider_id = 'local-llama'
    WHERE provider_id = 'claude-code' OR provider_id IS NULL;

    INSERT INTO migration_markers (migration)
    VALUES ('033_default_provider_local_llama');
END $$;
