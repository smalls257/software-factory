-- Migration 049: Multi-repo Git-backed & external plugin artifact registry.
--
-- WHY namespace + UNIQUE (namespace, name): SF-MIG-R001 forbids bare-name
-- uniqueness because teams share and compose registries across namespaces;
-- scoping uniqueness to (namespace, name) with DEFAULT 'local' keeps single-
-- tenant routes ergonomic while remaining multi-namespace safe from day 1.
--
-- WHY source_id REFERENCES artifact_sources(id) ON DELETE SET NULL: deleting a
-- git source preserves previously synced artifacts as local definitions instead
-- of cascading away active skills, prompts, or plugins mid-flight.

CREATE TABLE IF NOT EXISTS artifact_sources (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    namespace TEXT NOT NULL DEFAULT 'local',
    name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('git_repo', 'external_plugin')),
    repo_url TEXT NOT NULL,
    branch TEXT NOT NULL DEFAULT 'main',
    path_prefix TEXT NOT NULL DEFAULT '',
    auth_mode TEXT NOT NULL DEFAULT 'none' CHECK (auth_mode IN ('none', 'github_token', 'secret_ref')),
    auth_secret_ref TEXT,
    enabled BOOLEAN NOT NULL DEFAULT true,
    last_synced_at TIMESTAMPTZ,
    last_commit_sha TEXT,
    last_sync_status TEXT,
    last_sync_error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    UNIQUE (namespace, name)
);

CREATE INDEX IF NOT EXISTS idx_artifact_sources_ns_name ON artifact_sources (namespace, name);

CREATE TABLE IF NOT EXISTS skills (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    namespace TEXT NOT NULL DEFAULT 'local',
    name TEXT NOT NULL,
    version INT NOT NULL DEFAULT 1,
    description TEXT NOT NULL DEFAULT '',
    instructions TEXT NOT NULL DEFAULT '',
    tools JSONB NOT NULL DEFAULT '[]'::jsonb,
    tags JSONB NOT NULL DEFAULT '[]'::jsonb,
    source_id UUID REFERENCES artifact_sources(id) ON DELETE SET NULL,
    source_path TEXT,
    source_commit_sha TEXT,
    is_active BOOLEAN NOT NULL DEFAULT true,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    UNIQUE (namespace, name)
);

CREATE INDEX IF NOT EXISTS idx_skills_ns_name ON skills (namespace, name);
CREATE INDEX IF NOT EXISTS idx_skills_source_id ON skills (source_id);

CREATE TABLE IF NOT EXISTS prompts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    namespace TEXT NOT NULL DEFAULT 'local',
    name TEXT NOT NULL,
    version INT NOT NULL DEFAULT 1,
    description TEXT NOT NULL DEFAULT '',
    template TEXT NOT NULL DEFAULT '',
    parameters JSONB NOT NULL DEFAULT '[]'::jsonb,
    tags JSONB NOT NULL DEFAULT '[]'::jsonb,
    source_id UUID REFERENCES artifact_sources(id) ON DELETE SET NULL,
    source_path TEXT,
    source_commit_sha TEXT,
    is_active BOOLEAN NOT NULL DEFAULT true,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    UNIQUE (namespace, name)
);

CREATE INDEX IF NOT EXISTS idx_prompts_ns_name ON prompts (namespace, name);
CREATE INDEX IF NOT EXISTS idx_prompts_source_id ON prompts (source_id);

CREATE TABLE IF NOT EXISTS plugins (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    namespace TEXT NOT NULL DEFAULT 'local',
    name TEXT NOT NULL,
    version TEXT NOT NULL DEFAULT '1.0.0',
    kind TEXT NOT NULL CHECK (kind IN ('git_bundle', 'external')),
    description TEXT NOT NULL DEFAULT '',
    manifest JSONB NOT NULL DEFAULT '{}'::jsonb,
    source_url TEXT,
    source_id UUID REFERENCES artifact_sources(id) ON DELETE SET NULL,
    source_path TEXT,
    source_commit_sha TEXT,
    enabled BOOLEAN NOT NULL DEFAULT true,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    UNIQUE (namespace, name)
);

CREATE INDEX IF NOT EXISTS idx_plugins_ns_name ON plugins (namespace, name);
CREATE INDEX IF NOT EXISTS idx_plugins_source_id ON plugins (source_id);
