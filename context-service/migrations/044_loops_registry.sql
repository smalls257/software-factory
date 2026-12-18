-- Migration 044: the loops registry (composition core, slice 3).
--
-- WHY A DEFINITION TIER SEPARATE FROM EXECUTION: a Loop carries no project and
-- no schedule. Argo's WorkflowTemplate conflates the definition of a workflow
-- with the thing that gets instantiated, so "adopting" a template into a run
-- can mutate the template itself — definition and instance are one row. Task
-- A2's pins bind a loop_version to a project and schedule in a separate table;
-- nothing here ever gains a project_id or a schedule column, so adopting a
-- Loop cannot mutate its definition.
--
-- WHY loop_versions IS A SEPARATE TABLE: a Loop's identity (namespace, name)
-- is stable; its graph is not. Each publish is an immutable version row, so a
-- Pin can reference a specific (loop_id, version) and keep running the graph
-- it was pinned to even after the Loop gains a new version.
--
-- WHY repeat_config IS NULLABLE WITH NO DEFAULT: NULL means "this Loop runs
-- once"; a JSONB object means "this Loop may repeat", carrying the repeat
-- policy. That single distinction is what lets one noun (Loop) stand in for
-- what used to be two (lifecycle, a scheduled/repeating thing, and
-- loop_template, a run-once thing). A DEFAULT '{}' would make every run-once
-- Loop indistinguishable from a Loop that repeats with an empty policy, and
-- silently erase the distinction the merge depends on. Same reasoning applies
-- to graph, params and outputs: no source loop declares these implicitly, so
-- none of them gets a default that would fabricate a declaration.
--
-- WHY content_hash LIVES ON THE VERSION: it identifies exactly the graph,
-- params and outputs this version published, independent of the Loop's
-- mutable name/description. A Pin's own hash (Task A2) is computed over this
-- content_hash plus the Pin's bound params, so a Pin can prove which exact
-- definition content it is running without re-hashing the graph itself.
--
-- namespace is NOT NULL DEFAULT 'local' from day 1 — an inherited constraint.
-- Adding it later means backfilling every row in a live registry.

CREATE TABLE IF NOT EXISTS loops (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    namespace TEXT NOT NULL DEFAULT 'local',
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',

    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (namespace, name)
);

CREATE INDEX IF NOT EXISTS idx_loops_namespace_name ON loops (namespace, name);

CREATE TABLE IF NOT EXISTS loop_versions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    loop_id UUID NOT NULL REFERENCES loops (id),
    version INT NOT NULL,

    -- The node/edge structure an SDK-authored loop compiles from. No default:
    -- an empty graph is not a meaningful published version.
    graph JSONB,

    -- Declared input parameters. No default — see header.
    params JSONB,

    -- Array of state_fields names this version exposes as outputs. No
    -- default — see header.
    outputs JSONB,

    -- NULL = runs once. Object = may repeat, carrying the repeat policy.
    -- No default — see header; this is the distinction the table exists to
    -- preserve.
    repeat_config JSONB,

    -- Identifies this version's published content (graph + params + outputs).
    -- A Pin's own hash is computed over this value plus its bound params.
    content_hash TEXT NOT NULL,

    author TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (loop_id, version)
);

CREATE INDEX IF NOT EXISTS idx_loop_versions_loop_id ON loop_versions (loop_id);
