-- MCP Servers table
CREATE TABLE IF NOT EXISTS mcp_servers (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name                TEXT NOT NULL UNIQUE,
    description         TEXT NOT NULL DEFAULT '',
    transport           TEXT NOT NULL DEFAULT 'stdio',
    command             TEXT,
    args                JSONB NOT NULL DEFAULT '[]',
    env_vars            JSONB NOT NULL DEFAULT '{}',
    url                 TEXT,
    headers             JSONB NOT NULL DEFAULT '{}',
    is_system           BOOLEAN NOT NULL DEFAULT FALSE,
    default_permissions JSONB NOT NULL DEFAULT '{}',
    is_active           BOOLEAN NOT NULL DEFAULT TRUE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_mcp_servers_name ON mcp_servers (name);
CREATE INDEX IF NOT EXISTS idx_mcp_servers_is_active ON mcp_servers (is_active);

-- Add server_id FK to tools
ALTER TABLE tools
    ADD COLUMN IF NOT EXISTS server_id UUID REFERENCES mcp_servers(id) ON DELETE CASCADE;

-- Rename schema → input_schema (only if schema exists and input_schema doesn't)
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'tools' AND column_name = 'schema')
       AND NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'tools' AND column_name = 'input_schema')
    THEN
        ALTER TABLE tools RENAME COLUMN schema TO input_schema;
    END IF;
END $$;

-- Drop tool_type column
ALTER TABLE tools DROP COLUMN IF EXISTS tool_type;

CREATE INDEX IF NOT EXISTS idx_tools_server_id ON tools (server_id);
