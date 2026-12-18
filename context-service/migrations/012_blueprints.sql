CREATE TABLE IF NOT EXISTS blueprints (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name                TEXT NOT NULL UNIQUE,
    description         TEXT NOT NULL DEFAULT '',
    stack               TEXT,
    blueprint_type      TEXT NOT NULL DEFAULT 'development',
    author              TEXT NOT NULL DEFAULT '',
    state_schema        JSONB NOT NULL DEFAULT '{}',
    entry_node          TEXT NOT NULL DEFAULT '',
    scaffold_templates  JSONB NOT NULL DEFAULT '{}',
    gitignore_patterns  TEXT[] NOT NULL DEFAULT '{}',
    is_active           BOOLEAN NOT NULL DEFAULT TRUE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_blueprints_blueprint_type ON blueprints (blueprint_type);
CREATE INDEX IF NOT EXISTS idx_blueprints_stack ON blueprints (stack);
CREATE INDEX IF NOT EXISTS idx_blueprints_is_active ON blueprints (is_active);

CREATE TABLE IF NOT EXISTS blueprint_nodes (
    id               TEXT NOT NULL,
    blueprint_id     UUID NOT NULL REFERENCES blueprints (id) ON DELETE CASCADE,
    catalog_node_id  UUID REFERENCES catalog_nodes (id) ON DELETE SET NULL,
    catalog_version  INT,
    override_config  JSONB,
    PRIMARY KEY (blueprint_id, id)
);

CREATE INDEX IF NOT EXISTS idx_blueprint_nodes_blueprint_id ON blueprint_nodes (blueprint_id);
CREATE INDEX IF NOT EXISTS idx_blueprint_nodes_catalog_node_id ON blueprint_nodes (catalog_node_id);

CREATE TABLE IF NOT EXISTS blueprint_edges (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    blueprint_id UUID NOT NULL REFERENCES blueprints (id) ON DELETE CASCADE,
    source       TEXT NOT NULL,
    target       TEXT NOT NULL,
    condition    JSONB NOT NULL DEFAULT '{"always": true}',
    style        TEXT NOT NULL DEFAULT 'default',
    priority     INT NOT NULL DEFAULT 1
);

CREATE INDEX IF NOT EXISTS idx_blueprint_edges_blueprint_id ON blueprint_edges (blueprint_id);
