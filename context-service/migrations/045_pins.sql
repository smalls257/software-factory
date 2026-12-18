-- Migration 045: the pins table (composition core, slice 3, Gear 1).
--
-- WHY: a Pin is the execution tier — loop version + bound params + every
-- transitive ref resolved to an exact version, hashed. It replaces three
-- parallel snapshot mechanisms that today each capture a partial, differently
-- shaped view of "what actually ran": project_loop_snapshots, lifecycle_snapshots,
-- and project_loops.template_snapshot_hash. This table is the single execution
-- record those three collapse into.
--
-- WHY IMMUTABLE: a run executes a pin. "Re-running the same version yields the
-- same result" only means something if the pin a past run points to cannot
-- have changed underneath it. That is why there is no updated_at column — a
-- pin that can be updated is not a pin, it is a mutable snapshot with a
-- different name, i.e. exactly the thing this table exists to replace. If a
-- later reader needs a pin to say something different, the answer is to cut a
-- new pin, not to open this row for writing.
--
-- WHY UNIQUE (content_hash): content_hash is computed over the resolved
-- closure (loop version + bound params + every transitive ref's exact
-- version). Re-pinning identical content must return the existing row, not a
-- content-identical twin — the uniqueness constraint is what makes that true
-- at the database level rather than as a convention callers can forget.
--
-- WHY loop_version_id REFERENCES loop_versions(id): migration 044
-- (loops_registry, Task A1) landed in this shared working tree before this
-- migration was finalized (confirmed via git log — commit af4d3332), so the
-- foreign key is added directly rather than deferred. A pin with no matching
-- loop_versions row would be a pin to a definition that does not exist.
--
-- WHY bound_params AND closure HAVE NO DEFAULT: absent and empty are
-- different facts throughout this codebase (see 042_agents_registry.sql). A
-- DEFAULT '{}' would silently convert "resolution never ran" into "resolved
-- to nothing", which is not a state a pin should be able to be in.
--
-- namespace is NOT NULL DEFAULT 'local' from day 1 — an inherited constraint.
-- Adding it later means backfilling every row in a live registry.

CREATE TABLE IF NOT EXISTS pins (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    namespace TEXT NOT NULL DEFAULT 'local',
    loop_version_id UUID NOT NULL REFERENCES loop_versions (id),
    bound_params JSONB,
    closure JSONB,
    content_hash TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (content_hash)
);

CREATE INDEX IF NOT EXISTS idx_pins_namespace_loop_version ON pins (namespace, loop_version_id);
