-- Add task_prompt_template to catalog_nodes defaults JSONB
-- No column change needed — field is inside the defaults JSONB column.
-- This migration exists for documentation and ordering only.
-- Pydantic handles serialization of the new field automatically.

SELECT 1;
