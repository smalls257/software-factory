-- Migration 035: provider.available_models entries become {id, context_window}
-- objects instead of bare id strings, so context window can be declared per
-- MODEL rather than per PROVIDER.
--
-- WHY: PI_CONTEXT_WINDOW (introduced 5004a22b) lives in providers.env_vars,
-- which is per-provider. Measured on the live box, models sharing a provider
-- have different real windows (qwen3.6-35b-a3b=262144, gemma-4-e4b=131072) —
-- one provider-level number can only be correct for one of them. Widening
-- available_models lets factory/nodes/_shared.py::agent_env_overrides look up
-- the specific model and use its declared window, falling back to the
-- provider-level value when a model has none.
--
-- ONE-SHOT: src/main.py::_apply_migrations (20f6b183) records every migration
-- file in the context_schema_migrations ledger BEFORE running the next boot,
-- and skips anything already recorded — unlike 033/034, which predate that
-- ledger and guard themselves with a hand-rolled migration_markers table.
-- That guard is redundant here: the ledger already gives this file exactly
-- one execution ever, so a plain UPDATE is enough.
--
-- Bare-string entries are rewritten to {"id": <string>}; object entries
-- (including any hand-entered context_window) pass through unchanged. Rows
-- with a NULL or empty available_models array are left as-is — jsonb_agg over
-- zero elements returns NULL, which would wipe an already-empty array to NULL
-- for no reason.
UPDATE providers
SET available_models = (
        SELECT jsonb_agg(
                   CASE WHEN jsonb_typeof(elem) = 'string'
                        THEN jsonb_build_object('id', elem #>> '{}')
                        ELSE elem
                   END
               )
        FROM jsonb_array_elements(available_models) AS elem
    ),
    updated_at = now()
WHERE jsonb_typeof(available_models) = 'array'
  AND jsonb_array_length(available_models) > 0
  AND EXISTS (
      SELECT 1 FROM jsonb_array_elements(available_models) AS elem
      WHERE jsonb_typeof(elem) = 'string'
  );
