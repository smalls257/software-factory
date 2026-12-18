-- Add template trace columns to project_loops so the context-service can
-- record which template version was adopted and detect drift.
ALTER TABLE project_loops
    ADD COLUMN IF NOT EXISTS template_ref            TEXT NULL,
    ADD COLUMN IF NOT EXISTS template_version        INT  NULL,
    ADD COLUMN IF NOT EXISTS slot_values             JSONB NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS template_snapshot_hash  TEXT NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'chk_template_pair'
          AND conrelid = 'project_loops'::regclass
    ) THEN
        ALTER TABLE project_loops
            ADD CONSTRAINT chk_template_pair
            CHECK ((template_ref IS NULL) = (template_version IS NULL));
    END IF;
END$$;

-- Platform-wide nullable settings. Distinct from any orchestrator settings
-- because the context-service manages its own platform configuration,
-- and this value (default_loop_template) can legitimately be NULL (unset).
CREATE TABLE IF NOT EXISTS platform_settings (
    key   TEXT PRIMARY KEY,
    value TEXT NULL
);

INSERT INTO platform_settings (key, value)
VALUES ('default_loop_template', NULL)
ON CONFLICT (key) DO NOTHING;
