-- Migration 037: Backfill blueprints.stack from blueprint IDENTITY to canonical stack (tracker #61).
--
-- WHY: factory/scripts/seed_blueprints.py used to set `stack = name`, so the
-- live column carried blueprint IDENTITIES ("typescript_builder",
-- "autonomous_coder_python", "go_builder", "generic_coder", "catalog",
-- "intake") instead of the canonical vocabulary
-- (factory/stacks/_shared/canonical_stacks.py: dotnet | python | typescript |
-- go | generic) that factory/stacks/*/blueprint.py already declares via
-- `stack_label`. factory/agent_workspace/docker.py::_sandbox_image reads
-- `stack` verbatim to pick the sandbox container image — the identity/stack
-- mismatch caused two wrong-toolchain runs. The code-side fix
-- (seed_blueprints.py + docker.py's _STACK_IMAGES) now only understands
-- canonical values; this migration converts the rows that predate it.
--
-- MAPPING EVIDENCE — each blueprint's stack_label
-- (factory/stacks/<x>/blueprint.py):
--   dotnet                  -> dotnet     (already canonical; dotnet/blueprint.py stack_label="dotnet")
--   typescript_builder      -> typescript (typescript/blueprint.py stack_label="typescript")
--   autonomous_coder_python -> python     (python/blueprint.py stack_label="python")
--   go_builder               -> go         (go/blueprint.py stack_label="go")
--   generic_coder            -> generic    (generic/blueprint.py stack_label="generic")
--   catalog                  -> NULL       (not a code-building stack pipeline; per the tracker
--                                           #61 review, catalog/intake blueprints never carry a
--                                           RepoUrl, so they route to _provision_scratch_workspace
--                                           and never reach _sandbox_image — they have no
--                                           toolchain to select, so no stack is correct, not a
--                                           guess.)
--   intake                   -> NULL       (same reasoning as catalog)
--
-- IDEMPOTENT: the UPDATE only ever moves a row from a known pre-#61 identity
-- value to its canonical stack (or NULL for catalog/intake); a row already at
-- its canonical value, or at any value this migration does not recognize, is
-- left untouched by the WHERE clause — re-running it is a no-op. No
-- migration_markers guard is needed on top of that: src/main.py's
-- context_schema_migrations ledger already runs each migrations/*.sql file
-- at most once per database (see _apply_migrations), and this statement is
-- also safe to run again by hand.
--
-- ORDERING HAZARD: this migration must land BEFORE factory/agent_workspace/
-- docker.py's collapsed _STACK_IMAGES (canonical keys only) ships, or every
-- run against an un-migrated DB fails loudly at sandbox creation (no image
-- for "typescript_builder" etc.). See fix-61-report.md for the deploy order.
--
-- WORKFLOW REPLAY HAZARD: Temporal workflows serialize their resolved
-- catalog/blueprint at submission time. Any Running/Queued workflow in
-- flight when this migration (and the docker.py change) ship will replay
-- the PRE-migration stack value from its own serialized state, not a fresh
-- DB read — it must be terminated and the task requeued, or it will appear
-- to ignore this fix.

UPDATE blueprints
SET stack = CASE stack
    WHEN 'dotnet'                  THEN 'dotnet'
    WHEN 'typescript_builder'      THEN 'typescript'
    WHEN 'autonomous_coder_python' THEN 'python'
    WHEN 'go_builder'              THEN 'go'
    WHEN 'generic_coder'           THEN 'generic'
    WHEN 'catalog'                 THEN NULL
    WHEN 'intake'                  THEN NULL
END
WHERE stack IN (
    'dotnet', 'typescript_builder', 'autonomous_coder_python',
    'go_builder', 'generic_coder', 'catalog', 'intake'
)
AND stack IS DISTINCT FROM CASE stack
    WHEN 'dotnet'                  THEN 'dotnet'
    WHEN 'typescript_builder'      THEN 'typescript'
    WHEN 'autonomous_coder_python' THEN 'python'
    WHEN 'go_builder'              THEN 'go'
    WHEN 'generic_coder'           THEN 'generic'
    WHEN 'catalog'                 THEN NULL
    WHEN 'intake'                  THEN NULL
END;
