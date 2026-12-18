-- Test-only schema for tables OWNED by context-service. Integration tests run
-- without context-service, so PostgresFixture must materialize these. Kept in
-- sync with context-service/migrations/{027,029,030,031}. Production orchestrator
-- migrations MUST NOT declare these — context-service is the single DDL owner.

CREATE TABLE IF NOT EXISTS loop_templates (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name            TEXT NOT NULL UNIQUE,
    description     TEXT NOT NULL DEFAULT '',
    current_version INT  NOT NULL DEFAULT 1,
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS loop_template_versions (
    id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    template_id    UUID NOT NULL REFERENCES loop_templates(id) ON DELETE CASCADE,
    version        INT  NOT NULL,
    phases         JSONB NOT NULL DEFAULT '[]'::jsonb,
    cycle_config   JSONB NOT NULL DEFAULT '{}'::jsonb,
    slots          JSONB NOT NULL DEFAULT '[]'::jsonb,
    change_summary TEXT NOT NULL DEFAULT '',
    author         TEXT NOT NULL DEFAULT '',
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (template_id, version)
);

CREATE TABLE IF NOT EXISTS project_loops (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id      UUID NOT NULL,
    name            TEXT NOT NULL,
    phases          JSONB NOT NULL DEFAULT '[]'::jsonb,
    cycle_config    JSONB NOT NULL DEFAULT '{}'::jsonb,
    status          TEXT NOT NULL DEFAULT 'draft',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    template_ref            TEXT NULL,
    template_version        INT  NULL,
    slot_values             JSONB NOT NULL DEFAULT '{}'::jsonb,
    template_snapshot_hash  TEXT NULL,
    UNIQUE (project_id, name)
);

CREATE TABLE IF NOT EXISTS platform_settings (
    key   TEXT PRIMARY KEY,
    value TEXT NULL
);

CREATE TABLE IF NOT EXISTS intake_tasks (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id          UUID NOT NULL,
    epic_id             TEXT NOT NULL,
    task_id             TEXT NOT NULL,
    title               TEXT NOT NULL,
    description         TEXT NOT NULL DEFAULT '',
    acceptance_criteria JSONB NOT NULL DEFAULT '[]'::jsonb,
    files_of_interest   JSONB NOT NULL DEFAULT '[]'::jsonb,
    dependencies        JSONB NOT NULL DEFAULT '[]'::jsonb,
    estimate_hint       TEXT NULL,
    status              TEXT NOT NULL DEFAULT 'created' CHECK (status IN ('created')),
    jira_key            TEXT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_intake_tasks_project_epic_title
    ON intake_tasks (project_id, epic_id, title);
