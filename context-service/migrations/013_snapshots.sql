CREATE TABLE IF NOT EXISTS snapshots (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    blueprint_id     UUID NOT NULL REFERENCES blueprints (id) ON DELETE CASCADE,
    label            TEXT NOT NULL,
    description      TEXT NOT NULL DEFAULT '',
    status           TEXT NOT NULL DEFAULT 'active',
    resolved_config  JSONB NOT NULL DEFAULT '{}',
    run_count        INT NOT NULL DEFAULT 0,
    success_rate     FLOAT,
    avg_duration_seconds FLOAT,
    metrics          JSONB NOT NULL DEFAULT '{}',
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_by       TEXT NOT NULL DEFAULT '',
    UNIQUE (blueprint_id, label)
);

CREATE INDEX IF NOT EXISTS idx_snapshots_blueprint_id ON snapshots (blueprint_id);
CREATE INDEX IF NOT EXISTS idx_snapshots_status ON snapshots (status);
