-- Migration 048: drop the retired composition registries.
--
-- WHY: blueprints, lifecycles, project loops, loop templates, and blueprint
-- snapshots were each a separate home for "a composed unit of work". Migration
-- 044 collapsed them into one noun (the Loops registry) and 045 made pins the
-- single execution-shaped record, so no running code reads or writes these
-- tables any more — the routers, repositories, validators, and seeders that
-- did were deleted alongside this migration. Leaving the tables behind would
-- keep a second, silently diverging copy of every composition in the database.
--
-- `snapshots` is the blueprint-snapshot table (013) and is dropped with the
-- blueprints it references. Dropped in one statement with CASCADE so the
-- foreign keys between them (blueprint_nodes/edges/snapshots -> blueprints,
-- *_snapshots/_versions -> their heads) cannot order-block the drop.
-- IF EXISTS keeps a re-run, or a database that never held one of the older
-- tables, a no-op rather than a boot failure.
--
-- catalog_nodes is deliberately untouched: Actions and Gates still resolve
-- through it (pin_repository), and blueprint_nodes only ever referenced it
-- with ON DELETE SET NULL, so dropping them does not touch a catalog row.

DROP TABLE IF EXISTS
    blueprint_edges,
    blueprint_nodes,
    blueprint_versions,
    blueprints,
    snapshots,
    lifecycle_snapshots,
    lifecycles,
    project_loop_snapshots,
    project_loops,
    loop_template_versions,
    loop_templates
CASCADE;
