-- 029_loop_templates.sql
-- Versioned, code-authored loop templates. Projects adopt a template by
-- copy + slot_values; this table owns the canonical template definitions.

CREATE TABLE IF NOT EXISTS loop_templates (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name            TEXT NOT NULL UNIQUE,
    description     TEXT NOT NULL DEFAULT '',
    current_version INT NOT NULL DEFAULT 1,
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_loop_templates_active ON loop_templates (is_active) WHERE is_active = TRUE;

CREATE TABLE IF NOT EXISTS loop_template_versions (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    template_id     UUID NOT NULL REFERENCES loop_templates(id) ON DELETE CASCADE,
    version         INT NOT NULL,
    phases          JSONB NOT NULL DEFAULT '[]'::jsonb,
    cycle_config    JSONB NOT NULL DEFAULT '{}'::jsonb,
    slots           JSONB NOT NULL DEFAULT '[]'::jsonb,
    change_summary  TEXT NOT NULL DEFAULT '',
    author          TEXT NOT NULL DEFAULT '',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (template_id, version)
);

CREATE INDEX IF NOT EXISTS idx_loop_template_versions_template ON loop_template_versions (template_id, version DESC);
