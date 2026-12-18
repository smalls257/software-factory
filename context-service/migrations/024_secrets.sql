-- context-service/migrations/024_secrets.sql
-- Envelope-encrypted secret store with append-only audit log and versioned KEK.

CREATE TABLE IF NOT EXISTS kek_versions (
    version          INT         PRIMARY KEY,
    fingerprint      TEXT        NOT NULL,             -- SHA-256 of the KEK bytes, for detection
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    activated_at     TIMESTAMPTZ,                      -- NULL until this KEK version becomes active
    retired_at       TIMESTAMPTZ                       -- NULL while version is still usable
);

CREATE TABLE IF NOT EXISTS secrets (
    id               UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    scope_kind       TEXT        NOT NULL CHECK (scope_kind IN ('global','project','env','lifecycle')),
    project_id       TEXT,                             -- TEXT to avoid FK coupling; orchestrator owns projects
    env_name         TEXT,
    lifecycle_id     TEXT,
    name             TEXT        NOT NULL,
    version          INT         NOT NULL,
    kek_version      INT         NOT NULL REFERENCES kek_versions(version),
    wrapped_dek      BYTEA       NOT NULL,
    ciphertext       BYTEA       NOT NULL,
    iv               BYTEA       NOT NULL,
    auth_tag         BYTEA       NOT NULL,
    rotates_at       TIMESTAMPTZ,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by       TEXT        NOT NULL DEFAULT 'unknown',
    is_active        BOOLEAN     NOT NULL DEFAULT TRUE
);

-- One-row-per-version logical key.
CREATE UNIQUE INDEX IF NOT EXISTS idx_secrets_scope_name_version
    ON secrets (scope_kind, COALESCE(project_id,''), COALESCE(env_name,''),
                COALESCE(lifecycle_id,''), name, version);

-- Fast "latest version" lookup.
CREATE INDEX IF NOT EXISTS idx_secrets_scope_name_active
    ON secrets (scope_kind, project_id, env_name, lifecycle_id, name)
    WHERE is_active;

CREATE TABLE IF NOT EXISTS secret_audit_log (
    id               BIGSERIAL   PRIMARY KEY,
    ts               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    actor            TEXT        NOT NULL,
    actor_kind       TEXT        NOT NULL CHECK (actor_kind IN ('user','run','service')),
    action           TEXT        NOT NULL CHECK (action IN
                        ('write','rotate','delete','read','issue_token','kek_rotate')),
    scope_kind       TEXT        NOT NULL,
    project_id       TEXT,
    env_name         TEXT,
    lifecycle_id     TEXT,
    name             TEXT,
    version          INT,
    run_id           TEXT,
    success          BOOLEAN     NOT NULL,
    reason           TEXT
);

CREATE INDEX IF NOT EXISTS idx_audit_scope ON secret_audit_log (scope_kind, project_id, env_name, lifecycle_id);
CREATE INDEX IF NOT EXISTS idx_audit_ts    ON secret_audit_log (ts DESC);

-- Refuse UPDATE and DELETE on the audit log at the DB level — append-only.
CREATE OR REPLACE FUNCTION fn_reject_audit_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'secret_audit_log is append-only';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_audit_no_update ON secret_audit_log;
CREATE TRIGGER trg_audit_no_update
    BEFORE UPDATE OR DELETE ON secret_audit_log
    FOR EACH ROW EXECUTE FUNCTION fn_reject_audit_mutation();
