-- Agent scoring profiles — per-role weights for context compilation scoring.
-- Weights must sum to 1.0 (validated in application layer).

CREATE TABLE IF NOT EXISTS agent_scoring_profiles (
    role                    TEXT PRIMARY KEY,
    display_name            TEXT NOT NULL,
    description             TEXT NOT NULL DEFAULT '',
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT now()
);

INSERT INTO agent_scoring_profiles
    (role, display_name, description)
VALUES
    ('project_lead', 'Project Lead',  'Evaluates project progress and plans follow-up tasks.'),
    ('architect',    'Architect',     'Reviews architecture and designs systems. Values broad context.'),
    ('coder',        'Coder',         'Writes production code. Prioritizes frequently-used patterns.'),
    ('test_writer',  'Test Writer',   'Writes unit and integration tests.'),
    ('reviewer',     'Reviewer',      'Reviews code against policies. Prioritizes recent decisions.')
ON CONFLICT (role) DO NOTHING;

-- Graph fact access tracking — mirrors memory access_count for Graphiti facts.
CREATE TABLE IF NOT EXISTS graph_fact_access (
    fact_uuid        TEXT PRIMARY KEY,
    access_count     INTEGER NOT NULL DEFAULT 0,
    last_accessed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
