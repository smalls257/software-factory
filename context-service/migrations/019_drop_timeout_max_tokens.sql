-- Remove dead timeout and max_tokens keys from the catalog_nodes defaults JSONB column.
-- These fields were never used at runtime; AgentScoringProfile carries timeout_seconds
-- and max_tokens for actual execution configuration.
UPDATE catalog_nodes
SET defaults = defaults - 'timeout' - 'max_tokens'
WHERE defaults ? 'timeout' OR defaults ? 'max_tokens';
