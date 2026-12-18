-- Migration 038: Add gate_policy to catalog_nodes (tracker #49, context-service layer).
--
-- WHY: Temporal gate-machinery failures currently fall back to a single
-- hard-coded fail-closed default for every gate (F4 option A), regardless of
-- what an individual gate actually needs. This column lets a catalog node
-- declare its own failure posture — fail_open, fail_closed, or
-- route_to_human — so that decision becomes a fact the catalog carries
-- instead of a blanket default buried in the orchestrator. The C#
-- NodeConfig / HttpCatalogResolver and Python NodeConfig / execute_node
-- layers (built separately, not here) will read this value; this migration
-- only adds the fact for them to read.
--
-- NULL means "not declared", not a policy. A node that has never opted in
-- must stay NULL so a consumer can tell "no policy chosen" apart from
-- "explicitly chose fail_open" — collapsing those two facts into one
-- default value is exactly the kind of defect this migration exists to
-- avoid, so the column has no DEFAULT clause.
--
-- CONSTRAINT MECHANISM: a CHECK constraint, not an enum type, matching this
-- table's own required_secrets/node_type precedent of plain TEXT columns
-- validated at the Pydantic layer (src/models/__init__.py's GatePolicy) and
-- the DB layer both — a Postgres ENUM would need an ALTER TYPE migration
-- every time a value is added, which this codebase's TEXT+CHECK columns
-- avoid elsewhere (see chk_template_pair in
-- 030_loop_template_columns.sql, the pattern this migration copies).
--
-- IDEMPOTENT: ADD COLUMN IF NOT EXISTS is a no-op on replay; the CHECK
-- constraint is only added inside a guard against pg_constraint (same guard
-- shape as 030_loop_template_columns.sql's chk_template_pair), so re-running
-- this file twice is a clean no-op both times.

ALTER TABLE catalog_nodes
    ADD COLUMN IF NOT EXISTS gate_policy TEXT NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'chk_catalog_nodes_gate_policy'
          AND conrelid = 'catalog_nodes'::regclass
    ) THEN
        ALTER TABLE catalog_nodes
            ADD CONSTRAINT chk_catalog_nodes_gate_policy
            CHECK (gate_policy IS NULL OR gate_policy IN ('fail_open', 'fail_closed', 'route_to_human'));
    END IF;
END$$;
