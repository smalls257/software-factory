-- 031_intake_tasks.sql
-- Local canonical store for intake-created tasks. Jira mirror is optional
-- and best-effort — jira_key is nullable. Unique on (project_id, epic_id, title)
-- so create_tasks node reruns cleanly via INSERT ... ON CONFLICT DO NOTHING.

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

CREATE INDEX IF NOT EXISTS idx_intake_tasks_project
    ON intake_tasks (project_id);

CREATE INDEX IF NOT EXISTS idx_intake_tasks_epic
    ON intake_tasks (project_id, epic_id, task_id);
