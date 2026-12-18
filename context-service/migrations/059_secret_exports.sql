-- The hand-off ledger between the one-time operator export and migration 060's rewrite.
-- Keyed digests only (the key is per-run and never stored, so they cannot be guessed against): a rewrite may replace a stored literal with a secret:// reference solely when the
-- operator already exported that exact value to the worker, so a key is never destroyed unsaved.
-- The export tool runs this same DDL itself (it runs before this service boots), hence IF NOT EXISTS.
CREATE TABLE IF NOT EXISTS secret_exports (
    owner_kind   TEXT        NOT NULL,
    owner_id     TEXT        NOT NULL,
    env_key      TEXT        NOT NULL,
    secret_name  TEXT        NOT NULL,
    value_sha256 TEXT        NOT NULL,
    exported_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (owner_kind, owner_id, env_key)
);
