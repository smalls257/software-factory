-- context-service/migrations/026_lifecycles.sql
-- Lifecycle = graph of blueprint refs. Same top-level shape as a blueprint,
-- one level up. nodes/edges are jsonb arrays of LifecycleNodeConfig /
-- LifecycleEdgeConfig structures defined in src/models/lifecycles.py.

CREATE TABLE IF NOT EXISTS lifecycles (
    id              UUID PRIMARY KEY,
    name            VARCHAR(100) NOT NULL UNIQUE,
    description     TEXT NOT NULL DEFAULT '',
    stack           VARCHAR(50),
    context_schema  JSONB NOT NULL DEFAULT '{"fields":{}}'::jsonb,
    entry_node      VARCHAR(100) NOT NULL,
    nodes           JSONB NOT NULL DEFAULT '[]'::jsonb,
    edges           JSONB NOT NULL DEFAULT '[]'::jsonb,
    author          VARCHAR(100) NOT NULL DEFAULT '',
    is_active       BOOLEAN NOT NULL DEFAULT true,
    created_at      TIMESTAMP NOT NULL DEFAULT now(),
    updated_at      TIMESTAMP NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_lifecycles_stack ON lifecycles (stack);
CREATE INDEX IF NOT EXISTS idx_lifecycles_active ON lifecycles (is_active);

-- Immutable snapshot of a lifecycle at a point in time. A resolved snapshot
-- includes each referenced blueprint's current resolved_config inlined so the
-- run is reproducible even if blueprints move.
CREATE TABLE IF NOT EXISTS lifecycle_snapshots (
    id              UUID PRIMARY KEY,
    lifecycle_id    UUID NOT NULL REFERENCES lifecycles(id) ON DELETE CASCADE,
    label           VARCHAR(100) NOT NULL,
    resolved_config JSONB NOT NULL,
    created_at      TIMESTAMP NOT NULL DEFAULT now(),
    UNIQUE (lifecycle_id, label)
);

CREATE INDEX IF NOT EXISTS idx_lifecycle_snapshots_lifecycle
    ON lifecycle_snapshots (lifecycle_id, created_at DESC);
