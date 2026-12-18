-- Migration 039: Version blueprints instead of mutating them in place (tracker #117).
--
-- WHY: factory/scripts/seed_blueprints.py POSTs a full graph to
-- POST /api/blueprints on every deploy. Because `blueprints.name` was the
-- sole identity and the row was create-only, every re-seed of an existing
-- blueprint hit the 409 branch, which the seeder printed as "skipped" with
-- exit 0 — a Silent Fallback dressed as a successful deploy. No pipeline
-- graph change (e.g. #116's test_writer `blocked`-verdict fix) could ever
-- reach a running blueprint.
--
-- DECISION: versioning, not upsert. A workflow serializes its resolved
-- catalog/blueprint at submission time (see CLAUDE.md) and replays that
-- snapshot for its own lifetime regardless of what the DB row looks like
-- later — mutating the row in place would leave no record that the graph
-- underneath a past run ever changed. Each publish of changed content now
-- inserts a NEW blueprint row (new id, incremented version) rather than
-- overwriting the old one; the old row survives, unreferenced by future
-- resolution but still readable by name+version for audit.
--
-- SCHEMA CHANGE:
--   version     INT, starts at 1. `blueprints.name` was UNIQUE; multiple
--               versions of the same name now coexist as separate rows, so
--               identity moves to (name, version).
--   is_current  BOOLEAN. Exactly one row per (name) may be TRUE among active
--               rows — enforced by a partial unique index rather than a
--               naive `MAX(version)` scan, so resolution ("what does a new
--               submission get?") is one indexed lookup, not a computed
--               aggregate every caller has to remember to write correctly.
--
-- EFFECT ON LIVE DATA: every existing blueprint row is untouched except for
-- two new columns. ADD COLUMN ... DEFAULT sets version=1, is_current=TRUE on
-- every row that exists today — each pre-migration blueprint becomes its own
-- v1, exactly as if it had been published once under the new scheme. No
-- wipe, no row deleted, no id changed.
--
-- IDEMPOTENT: ADD COLUMN IF NOT EXISTS and the guarded constraint/index
-- blocks make re-running this file a no-op (matches the
-- 030_loop_template_columns.sql / 038_catalog_gate_policy.sql precedent).

ALTER TABLE blueprints
    ADD COLUMN IF NOT EXISTS version INT NOT NULL DEFAULT 1,
    ADD COLUMN IF NOT EXISTS is_current BOOLEAN NOT NULL DEFAULT TRUE;

-- Identity moves from name alone to (name, version) — a name now legitimately
-- has one row per published version.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'blueprints_name_key'
          AND conrelid = 'blueprints'::regclass
    ) THEN
        ALTER TABLE blueprints DROP CONSTRAINT blueprints_name_key;
    END IF;
END$$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'blueprints_name_version_key'
          AND conrelid = 'blueprints'::regclass
    ) THEN
        ALTER TABLE blueprints
            ADD CONSTRAINT blueprints_name_version_key UNIQUE (name, version);
    END IF;
END$$;

-- At most one current, active row per name — this is what a new task
-- submission resolves against. An in-flight run never re-reads this index;
-- it replays its own serialized snapshot (see WHY above), so flipping
-- is_current on publish cannot affect a run already underway.
CREATE UNIQUE INDEX IF NOT EXISTS idx_blueprints_name_current
    ON blueprints (name)
    WHERE is_current AND is_active;
