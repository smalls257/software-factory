-- Migration 043: retire the stale reviewer model in agent_scoring_profiles.
--
-- WHY: factory/nodes/_shared.py:resolve_model_binding merges catalog_nodes
-- last, so catalog_nodes.reviewer.defaults.model (qwen/qwen3.6-35b-a3b) always
-- wins over agent_scoring_profiles.reviewer.model (google/gemma-4-e4b) at
-- runtime. The gemma value has therefore never been active — it has been
-- inert since whenever the two rows diverged, with nothing surfacing the
-- disagreement because the losing side of a merge doesn't error, it just
-- loses. It surfaced by accident during live verification on 2026-08-14.
--
-- The operator confirmed on 2026-08-14: gemma is stale, retire it. The sibling
-- profiles (coder, test_writer) already agree with their catalog rows on
-- qwen/qwen3.6-35b-a3b — reviewer was the lone divergence. This migration
-- aligns the stored value with what actually executes, so a reader of
-- agent_scoring_profiles is no longer told a story the pipeline doesn't act on.
--
-- STOPGAP, NOT THE FIX: catalog_nodes remains the winning source; this only
-- corrects the losing one so it stops being misleading. The real fix is
-- deleting agent_scoring_profiles.model once Gear 1 moves the runtime read
-- onto the composition-core registry. Do not read this column as
-- authoritative in new code before that lands.
--
-- IDEMPOTENT: a WHERE role = 'reviewer' UPDATE is naturally re-runnable —
-- reapplying it after the value already matches is a no-op, not an error.

UPDATE agent_scoring_profiles
SET model = 'qwen/qwen3.6-35b-a3b'
WHERE role = 'reviewer';
