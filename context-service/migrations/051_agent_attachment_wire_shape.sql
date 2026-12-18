-- Migration 051: agents saved by the Agent Builder carry the shape the rest of the system reads.
--
-- The builder used to write `attached_skills` / `attached_prompts` (nothing read them, so a
-- saved agent ran without its skills) and `readonly: true` (the worker iterated a boolean and
-- crashed). The wire shape is now `names` / `prompts` and `readonly: ["."]` (see AgentSkills).
-- Re-runnable: after the first run no row matches either WHERE clause.

UPDATE agents
SET skills = (
    (skills - 'attached_skills' - 'attached_prompts')
    || jsonb_build_object('names', COALESCE((
        SELECT jsonb_agg(DISTINCT v) FROM jsonb_array_elements_text(
            COALESCE(skills -> 'names', '[]'::jsonb) || COALESCE(skills -> 'attached_skills', '[]'::jsonb)) AS t(v)
    ), '[]'::jsonb))
    || CASE WHEN skills ? 'attached_prompts' OR skills ? 'prompts' THEN jsonb_build_object('prompts', COALESCE((
        SELECT jsonb_agg(DISTINCT v) FROM jsonb_array_elements_text(
            COALESCE(skills -> 'prompts', '[]'::jsonb) || COALESCE(skills -> 'attached_prompts', '[]'::jsonb)) AS t(v)
    ), '[]'::jsonb)) ELSE '{}'::jsonb END
)
WHERE jsonb_typeof(skills) = 'object' AND (skills ? 'attached_skills' OR skills ? 'attached_prompts');

UPDATE agents
SET execution_environment = jsonb_set(execution_environment, '{readonly}',
    CASE WHEN execution_environment -> 'readonly' = 'true'::jsonb THEN '["."]'::jsonb ELSE '[]'::jsonb END)
WHERE jsonb_typeof(execution_environment) = 'object'
  AND execution_environment -> 'readonly' IN ('true'::jsonb, 'false'::jsonb);
