-- Migration 006: Remove per-role scoring weights and budget allocations.
-- Weights are now hardcoded in scoring.py / budget.py with sensible defaults.
-- Agent profiles only store execution config: provider, model, timeout, etc.

ALTER TABLE agent_scoring_profiles
    DROP COLUMN IF EXISTS w_similarity,
    DROP COLUMN IF EXISTS w_recency,
    DROP COLUMN IF EXISTS w_confidence,
    DROP COLUMN IF EXISTS w_frequency,
    DROP COLUMN IF EXISTS w_scope,
    DROP COLUMN IF EXISTS recency_decay_rate,
    DROP COLUMN IF EXISTS budget_pct_memories,
    DROP COLUMN IF EXISTS budget_pct_graph,
    DROP COLUMN IF EXISTS budget_pct_conversation;
