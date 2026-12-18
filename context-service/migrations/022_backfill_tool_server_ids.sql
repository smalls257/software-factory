-- Backfill server_id on tools that were seeded before mcp_servers table existed
UPDATE tools SET server_id = mcp_servers.id
FROM mcp_servers
WHERE tools.server_id IS NULL
  AND mcp_servers.name = CASE tools.name
    WHEN 'git'                  THEN 'orchestrator_tools'
    WHEN 'file_read'            THEN 'orchestrator_tools'
    WHEN 'file_write'           THEN 'orchestrator_tools'
    WHEN 'shell'                THEN 'orchestrator_tools'
    WHEN 'github_api'           THEN 'orchestrator_tools'
    WHEN 'dotnet_cli'           THEN 'dotnet_cli'
    WHEN 'submit_coder_report'  THEN 'output_tools'
    WHEN 'submit_test_report'   THEN 'output_tools'
    WHEN 'submit_review'        THEN 'output_tools'
    ELSE NULL
  END;
