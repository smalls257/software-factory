-- Migration 052: a tool is identified by (server_id, name), not by name alone.
--
-- WHY: 015 made `name` globally unique, so two MCP servers that each expose a tool called
-- `search` collided on discovery (a 500), and discovery updated/deactivated "the" tool by
-- name, touching the wrong server's row. The schema now says what identifies a tool.
-- Tools without a server (hand-created rows) stay unique by name via the partial index,
-- because NULLs never collide in a plain composite unique constraint.
-- Re-runnable: every statement is guarded.

ALTER TABLE tools DROP CONSTRAINT IF EXISTS tools_name_key;

CREATE UNIQUE INDEX IF NOT EXISTS uq_tools_server_name ON tools (server_id, name) WHERE server_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_tools_serverless_name ON tools (name) WHERE server_id IS NULL;
