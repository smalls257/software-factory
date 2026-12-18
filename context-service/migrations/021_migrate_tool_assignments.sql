-- Migrate tool_assignments JSON from tool_name to tool_ref format
-- Maps each tool_name to server_name/tool_name using known tool→server mappings
UPDATE catalog_nodes
SET tool_assignments = (
    SELECT jsonb_agg(
        CASE
            WHEN elem ? 'tool_name' THEN
                jsonb_build_object(
                    'tool_ref',
                    CASE elem->>'tool_name'
                        WHEN 'git'         THEN 'orchestrator_tools/git'
                        WHEN 'file_write'  THEN 'orchestrator_tools/file_write'
                        WHEN 'file_read'   THEN 'orchestrator_tools/file_read'
                        WHEN 'shell'       THEN 'orchestrator_tools/shell'
                        WHEN 'github_api'  THEN 'orchestrator_tools/github_api'
                        WHEN 'dotnet_cli'  THEN 'dotnet_cli/dotnet_cli'
                        ELSE 'orchestrator_tools/' || (elem->>'tool_name')
                    END,
                    'permissions', COALESCE(elem->'permissions', '{}'::jsonb)
                )
            ELSE elem
        END
    )
    FROM jsonb_array_elements(tool_assignments::jsonb) AS elem
)
WHERE tool_assignments::text LIKE '%tool_name%';

-- Also migrate any catalog_node_versions that have old format
UPDATE catalog_node_versions
SET config_snapshot = jsonb_set(
    config_snapshot,
    '{tool_assignments}',
    (
        SELECT COALESCE(jsonb_agg(
            CASE
                WHEN elem ? 'tool_name' THEN
                    jsonb_build_object(
                        'tool_ref',
                        CASE elem->>'tool_name'
                            WHEN 'git'         THEN 'orchestrator_tools/git'
                            WHEN 'file_write'  THEN 'orchestrator_tools/file_write'
                            WHEN 'file_read'   THEN 'orchestrator_tools/file_read'
                            WHEN 'shell'       THEN 'orchestrator_tools/shell'
                            WHEN 'github_api'  THEN 'orchestrator_tools/github_api'
                            WHEN 'dotnet_cli'  THEN 'dotnet_cli/dotnet_cli'
                            ELSE 'orchestrator_tools/' || (elem->>'tool_name')
                        END,
                        'permissions', COALESCE(elem->'permissions', '{}'::jsonb)
                    )
                ELSE elem
            END
        ), '[]'::jsonb)
        FROM jsonb_array_elements(config_snapshot->'tool_assignments') AS elem
    )
)
WHERE config_snapshot::text LIKE '%tool_name%';
