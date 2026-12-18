-- 027_project_loops.sql
CREATE TABLE IF NOT EXISTS project_loops (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id      UUID NOT NULL,
    name            TEXT NOT NULL,
    phases          JSONB NOT NULL DEFAULT '[]'::jsonb,
    cycle_config    JSONB NOT NULL DEFAULT '{}'::jsonb,
    status          TEXT NOT NULL DEFAULT 'draft',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (project_id, name)
);

CREATE INDEX IF NOT EXISTS idx_project_loops_project ON project_loops (project_id);
CREATE INDEX IF NOT EXISTS idx_project_loops_status ON project_loops (status);

CREATE TABLE IF NOT EXISTS project_loop_snapshots (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    loop_id         UUID NOT NULL REFERENCES project_loops(id) ON DELETE CASCADE,
    version         INT NOT NULL,
    phases          JSONB NOT NULL,
    cycle_config    JSONB NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (loop_id, version)
);

CREATE INDEX IF NOT EXISTS idx_project_loop_snapshots_loop ON project_loop_snapshots (loop_id, created_at DESC);
