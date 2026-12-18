CREATE TABLE IF NOT EXISTS catalog_nodes (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name        TEXT NOT NULL UNIQUE,
    version     INT NOT NULL DEFAULT 1,
    description TEXT NOT NULL DEFAULT '',
    tags        TEXT[] NOT NULL DEFAULT '{}',
    author      TEXT NOT NULL DEFAULT '',
    node_type   TEXT NOT NULL,
    function_ref TEXT NOT NULL DEFAULT '',
    reads       TEXT[] NOT NULL DEFAULT '{}',
    writes      TEXT[] NOT NULL DEFAULT '{}',
    defaults    JSONB NOT NULL DEFAULT '{}',
    is_active   BOOLEAN NOT NULL DEFAULT TRUE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_catalog_nodes_node_type ON catalog_nodes (node_type);
CREATE INDEX IF NOT EXISTS idx_catalog_nodes_tags ON catalog_nodes USING gin (tags);
CREATE INDEX IF NOT EXISTS idx_catalog_nodes_is_active ON catalog_nodes (is_active);

CREATE TABLE IF NOT EXISTS catalog_node_versions (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    catalog_node_id UUID NOT NULL REFERENCES catalog_nodes (id) ON DELETE CASCADE,
    version         INT NOT NULL,
    config_snapshot JSONB NOT NULL DEFAULT '{}',
    change_summary  TEXT NOT NULL DEFAULT '',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_by      TEXT NOT NULL DEFAULT '',
    UNIQUE (catalog_node_id, version)
);

CREATE INDEX IF NOT EXISTS idx_catalog_node_versions_node_id ON catalog_node_versions (catalog_node_id);
