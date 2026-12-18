-- The orchestrator_tools registry entry once described the chat agents' MCP server (sub-agents, task
-- creation). That server is gone; the entry now only groups the catalog records for built-in workspace
-- tools (git, GitHub API, file read/write, shell), so its description says that.
UPDATE mcp_servers
SET description = 'Built-in workspace tools: git, GitHub API, file read/write, shell'
WHERE name = 'orchestrator_tools' AND description = 'Sub-agent and tool discovery';
