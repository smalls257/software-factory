-- Context Service schema
-- Applied automatically on startup if not present.

CREATE TABLE IF NOT EXISTS memories (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    content       TEXT NOT NULL,
    memory_type   VARCHAR(50) NOT NULL,
    scope         VARCHAR(50) NOT NULL,
    scope_id      VARCHAR(255) NOT NULL,
    provenance    JSONB NOT NULL DEFAULT '{}',
    confidence    FLOAT NOT NULL DEFAULT 0.8,
    valid_from    TIMESTAMPTZ NOT NULL DEFAULT now(),
    valid_until   TIMESTAMPTZ,
    version       INT NOT NULL DEFAULT 1,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    access_count  INT NOT NULL DEFAULT 0,
    last_accessed_at TIMESTAMPTZ,
    qdrant_id     UUID
);

CREATE INDEX IF NOT EXISTS memories_scope_idx ON memories (scope, scope_id);
CREATE INDEX IF NOT EXISTS memories_type_idx ON memories (memory_type);
CREATE INDEX IF NOT EXISTS memories_confidence_idx ON memories (confidence);
CREATE INDEX IF NOT EXISTS memories_created_idx ON memories (created_at DESC);
