-- SP1 reshape: PhaseConfig replaced `agents` + `lifecycle_ref` with `lifecycles: list[LifecycleInvocation]`.
-- PhaseConfig now sets extra="forbid", so legacy phase JSONB rows reject validation
-- with "extra inputs not permitted" for agents/lifecycle_ref and missing "lifecycles".
-- Idempotent: re-running drops fields that are already gone and preserves existing
-- `lifecycles` arrays via COALESCE.

UPDATE loop_template_versions SET phases = (
    SELECT jsonb_agg(
        (phase - 'agents' - 'lifecycle_ref')
        || jsonb_build_object('lifecycles', COALESCE(phase->'lifecycles', '[]'::jsonb))
    )
    FROM jsonb_array_elements(phases) AS phase
)
WHERE EXISTS (
    SELECT 1 FROM jsonb_array_elements(phases) AS p
    WHERE p ? 'agents' OR p ? 'lifecycle_ref' OR NOT (p ? 'lifecycles')
);

UPDATE project_loops SET phases = (
    SELECT jsonb_agg(
        (phase - 'agents' - 'lifecycle_ref')
        || jsonb_build_object('lifecycles', COALESCE(phase->'lifecycles', '[]'::jsonb))
    )
    FROM jsonb_array_elements(phases) AS phase
)
WHERE EXISTS (
    SELECT 1 FROM jsonb_array_elements(phases) AS p
    WHERE p ? 'agents' OR p ? 'lifecycle_ref' OR NOT (p ? 'lifecycles')
);
