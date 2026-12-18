-- Migration 041: Deactivate go_builder and generic_coder blueprints (tracker #66).
--
-- WHY: `go` and `generic` were canonical stacks (CANONICAL_STACKS in
-- factory/stacks/_shared/canonical_stacks.py) with no sandbox image behind
-- them — factory/agent_workspace/docker.py's _sandbox_image raises rather
-- than silently running either stack in the .NET container (trackers
-- #30/#61's fix, and it stays). That fail-loud guard is correct; the actual
-- defect is that the taxonomy advertised a capability nothing implements.
-- The operator decided (tracker #66, 2026-08) to remove `go` and `generic`
-- from the canonical list rather than build the images, "for now".
--
-- factory/scripts/seed_blueprints.py no longer publishes go_builder or
-- generic_coder (removed from _STACKS / BLUEPRINT_STACK), so both rows stop
-- receiving new versions. This migration deactivates their current row the
-- same way the application does it (see
-- BlueprintRepository.deactivate in context-service/src/implementations/
-- blueprint_repository.py) so neither name resolves for a NEW task
-- submission (idx_blueprints_name_current is keyed on is_current AND
-- is_active). Existing history, nodes, and edges are untouched — nothing is
-- deleted — and this is reversible: flip is_active back to TRUE, or just
-- re-add the stacks to _STACKS/BLUEPRINT_STACK/CANONICAL_STACKS and re-run
-- the seeder, which publishes a fresh version and supersedes this row.
--
-- ONE-SHOT: src/main.py::_apply_migrations records this file in the
-- context_schema_migrations ledger and never re-executes it — a plain
-- UPDATE is sufficient, no marker table needed. Matches 040's precedent.

UPDATE blueprints
SET is_active = FALSE,
    updated_at = now()
WHERE name IN ('go_builder', 'generic_coder')
  AND is_active = TRUE
  AND is_current = TRUE;
