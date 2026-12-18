CREATE TABLE IF NOT EXISTS state_fields (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name        TEXT NOT NULL UNIQUE,
    field_type  TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    constraints JSONB NOT NULL DEFAULT '{}',
    default_value JSONB,
    is_active   BOOLEAN NOT NULL DEFAULT TRUE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_state_fields_name ON state_fields (name);
CREATE INDEX IF NOT EXISTS idx_state_fields_field_type ON state_fields (field_type);
CREATE INDEX IF NOT EXISTS idx_state_fields_is_active ON state_fields (is_active);
