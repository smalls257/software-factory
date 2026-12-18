-- Migration 042: the agents registry (composition core, slice 2).
--
-- WHY: an agent role is currently described in three places — factory/recipes/*.yaml
-- (prompt, params), catalog_nodes rows of node_type='agent' (model binding, tool
-- assignments), and agent_scoring_profiles (model binding again, plus fields with
-- no reader). Nothing declares which one is authoritative, so precedence is a
-- property of dict-merge argument order in factory/nodes/_shared.py:254-260 rather
-- than a stated fact. This table is the single definition home those three collapse
-- into.
--
-- WHY COLUMNS, NOT ONE JSONB DOCUMENT: catalog_nodes.defaults already holds
-- `tools` and `permissions` keys that nothing writes and nothing reads, and that
-- went unnoticed for as long as it did because a JSON key's absence is invisible.
-- The six concepts an Agent carries each get a column so an unpopulated one shows
-- up in \d agents.
--
-- WHY execution_environment IS A CONCEPT: unix_user, readonly and max_retries are
-- read at runtime by role_runner.py and factory/isolation/*, and fit none of the
-- design's original five concepts. Omitting them would leave the definition unable
-- to express a role that runs today. Recorded as Amendment 3 to the design.
--
-- namespace is NOT NULL DEFAULT 'local' from day 1 — an inherited constraint. Adding
-- it later means backfilling every row in a live registry.
--
-- NULL in a concept column means "this agent declares nothing here", which is
-- distinct from an empty object meaning "declares nothing, deliberately". Slice 2's
-- derivation writes NULL where the source representation had no value at all, so a
-- later reader can tell "never had one" from "has one, and it is empty".

CREATE TABLE IF NOT EXISTS agents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    namespace TEXT NOT NULL DEFAULT 'local',
    name TEXT NOT NULL,
    version INT NOT NULL DEFAULT 1,
    description TEXT NOT NULL DEFAULT '',

    prompt JSONB,
    params JSONB,
    model_binding JSONB,
    skills JSONB,
    output_contract JSONB,
    execution_environment JSONB,

    -- Which older representations this row was derived from, e.g.
    -- {"recipe": "factory/recipes/coder.yaml", "catalog_node": "coder",
    --  "agent_profile": "coder"}. A hand-authored row leaves this NULL. The
    -- dated removal of the legacy vocabulary needs this to know what it may drop.
    derived_from JSONB,

    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (namespace, name, version)
);

CREATE INDEX IF NOT EXISTS idx_agents_namespace_name ON agents (namespace, name);
