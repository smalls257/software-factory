using Npgsql;

namespace FactoryOrchestrator.Infrastructure.Persistence;

/// <summary>
/// Applies numbered SQL migrations on startup. Simple and explicit — no ORM magic.
/// </summary>
public static class Migrations
{
    // Attention items raised before the worker sent its run id were stored with an all-zero run_id,
    // which the UI then requested as /api/runs/00000000-... and got a 404. A row is repaired only
    // when exactly one run of its task was live at created_at; ambiguous or unmatched rows stay as
    // they are rather than being attached to a guess.
    public const string BackfillAttentionRunIdsSql = """
        UPDATE attention_items a
        SET run_id = m.run_id
        FROM (
            SELECT a2.id AS attention_id, (array_agg(r.id))[1] AS run_id
            FROM attention_items a2
            JOIN runs r ON r.task_id = a2.task_id
             AND a2.created_at >= (r.started_at AT TIME ZONE 'UTC')
             AND (r.completed_at IS NULL OR a2.created_at <= (r.completed_at AT TIME ZONE 'UTC'))
            WHERE a2.run_id = '00000000-0000-0000-0000-000000000000'
            GROUP BY a2.id
            HAVING COUNT(*) = 1
        ) m
        WHERE a.id = m.attention_id;
        """;

    // The platform defaults for run placement (user decision: docker -> pi, local -> cli,
    // codespaces -> cli). Rows, not constants: an operator edits them in Settings, and a
    // re-applied migration never overwrites an edit.
    public const string SeedPlacementSettingsSql = """
        INSERT INTO factory_settings (key, value) VALUES
            ('sandbox.default_mode', 'docker'),
            ('engine.default.docker', 'pi'),
            ('engine.default.local', 'cli'),
            ('engine.default.codespaces', 'cli'),
            ('engine.label.pi', 'PI agent'),
            ('engine.label.cli', 'CLI agent')
        ON CONFLICT (key) DO NOTHING;
        """;

    /// <param name="getEnv">Where a migration's preflight reads environment variables; a seam so tests need not touch the process environment.</param>
    public static async Task ApplyAsync(string connectionString, Func<string, string?>? getEnv = null)
    {
        await using var conn = new NpgsqlConnection(connectionString);
        await conn.OpenAsync();

        await EnsureMigrationsTableAsync(conn);

        var migrations = GetMigrations().Concat(WorkerSecretMigrations.All).Concat(TriggerAuthorMigrations.All).Concat(WebhookReplayMigrations.All);
        foreach (var (version, sql) in migrations)
        {
            if (await IsMigrationAppliedAsync(conn, version)) continue;
            await WorkerSecretMigrations.PreflightAsync(conn, version, getEnv ?? Environment.GetEnvironmentVariable);
            await ApplyMigrationAsync(conn, version, sql);
        }
    }

    private static async Task EnsureMigrationsTableAsync(NpgsqlConnection conn)
    {
        await using var cmd = conn.CreateCommand();
        cmd.CommandText = """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version     INT PRIMARY KEY,
                applied_at  TIMESTAMP DEFAULT now()
            );
            """;
        await cmd.ExecuteNonQueryAsync();
    }

    private static async Task<bool> IsMigrationAppliedAsync(NpgsqlConnection conn, int version)
    {
        await using var cmd = conn.CreateCommand();
        cmd.CommandText = "SELECT 1 FROM schema_migrations WHERE version = @v";
        cmd.Parameters.AddWithValue("v", version);
        var result = await cmd.ExecuteScalarAsync();
        return result is not null;
    }

    private static async Task ApplyMigrationAsync(NpgsqlConnection conn, int version, string sql)
    {
        await using var tx = await conn.BeginTransactionAsync();
        try
        {
            await using var cmd = conn.CreateCommand();
            cmd.Transaction = tx;
            cmd.CommandText = sql;
            await cmd.ExecuteNonQueryAsync();

            await using var mark = conn.CreateCommand();
            mark.Transaction = tx;
            mark.CommandText = "INSERT INTO schema_migrations (version) VALUES (@v)";
            mark.Parameters.AddWithValue("v", version);
            await mark.ExecuteNonQueryAsync();

            await tx.CommitAsync();
        }
        catch
        {
            await tx.RollbackAsync();
            throw;
        }
    }

    private static IEnumerable<(int version, string sql)> GetMigrations() =>
    [
        (1, """
            CREATE TABLE IF NOT EXISTS tasks (
                id          UUID PRIMARY KEY,
                title       VARCHAR NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                repo        VARCHAR NOT NULL,
                repo_url    VARCHAR,
                blueprint   VARCHAR NOT NULL,
                priority    INT NOT NULL DEFAULT 1,
                status      VARCHAR NOT NULL DEFAULT 'Queued',
                created_at  TIMESTAMP NOT NULL DEFAULT now(),
                updated_at  TIMESTAMP NOT NULL DEFAULT now()
            );

            CREATE TABLE IF NOT EXISTS runs (
                id            UUID PRIMARY KEY,
                task_id       UUID NOT NULL REFERENCES tasks(id),
                status        VARCHAR NOT NULL DEFAULT 'Running',
                attempt       INT NOT NULL DEFAULT 1,
                pr_url        VARCHAR,
                error         TEXT,
                process_id    INT,
                container_id  VARCHAR,
                started_at    TIMESTAMP NOT NULL DEFAULT now(),
                completed_at  TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS run_steps (
                id            UUID PRIMARY KEY,
                run_id        UUID NOT NULL REFERENCES runs(id),
                node_name     VARCHAR NOT NULL,
                status        VARCHAR NOT NULL,
                started_at    TIMESTAMP,
                completed_at  TIMESTAMP,
                output        TEXT
            );

            CREATE TABLE IF NOT EXISTS repo_claims (
                id          UUID PRIMARY KEY,
                repo        VARCHAR NOT NULL,
                task_id     UUID NOT NULL REFERENCES tasks(id),
                claimed_at  TIMESTAMP NOT NULL DEFAULT now(),
                released_at TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS task_dependencies (
                task_id         UUID NOT NULL REFERENCES tasks(id),
                depends_on      UUID NOT NULL REFERENCES tasks(id),
                dependency_type VARCHAR NOT NULL DEFAULT 'task_complete',
                PRIMARY KEY (task_id, depends_on)
            );

            CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
            CREATE INDEX IF NOT EXISTS idx_tasks_repo ON tasks(repo);
            CREATE INDEX IF NOT EXISTS idx_runs_task_id ON runs(task_id);
            CREATE INDEX IF NOT EXISTS idx_run_steps_run_id ON run_steps(run_id);
            CREATE INDEX IF NOT EXISTS idx_repo_claims_repo ON repo_claims(repo) WHERE released_at IS NULL;
            """),

        (2, """
            -- Projects
            CREATE TABLE IF NOT EXISTS projects (
                id          UUID PRIMARY KEY,
                name        VARCHAR NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                status      VARCHAR NOT NULL DEFAULT 'Active',
                created_at  TIMESTAMP NOT NULL DEFAULT now(),
                updated_at  TIMESTAMP NOT NULL DEFAULT now()
            );

            CREATE TABLE IF NOT EXISTS project_repos (
                project_id  UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                repo        VARCHAR NOT NULL,
                repo_url    VARCHAR,
                tech_stack  VARCHAR,
                conventions TEXT,
                PRIMARY KEY (project_id, repo)
            );

            CREATE TABLE IF NOT EXISTS project_goals (
                id           UUID PRIMARY KEY,
                project_id   UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                description  TEXT NOT NULL,
                status       VARCHAR NOT NULL DEFAULT 'Active',
                created_at   TIMESTAMP NOT NULL DEFAULT now(),
                completed_at TIMESTAMP
            );

            -- Conversations
            CREATE TABLE IF NOT EXISTS conversations (
                id          UUID PRIMARY KEY,
                project_id  UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                agent_role  VARCHAR NOT NULL,
                created_at  TIMESTAMP NOT NULL DEFAULT now()
            );

            CREATE TABLE IF NOT EXISTS conversation_messages (
                id              UUID PRIMARY KEY,
                conversation_id UUID NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                role            VARCHAR NOT NULL,
                content         TEXT NOT NULL,
                metadata        JSONB,
                created_at      TIMESTAMP NOT NULL DEFAULT now()
            );

            -- Agent Memory
            CREATE TABLE IF NOT EXISTS agent_memory (
                id          UUID PRIMARY KEY,
                project_id  UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                agent_role  VARCHAR NOT NULL,
                category    VARCHAR NOT NULL,
                content     TEXT NOT NULL,
                created_at  TIMESTAMP NOT NULL DEFAULT now()
            );

            -- Link tasks to projects
            ALTER TABLE tasks ADD COLUMN IF NOT EXISTS project_id UUID REFERENCES projects(id);
            ALTER TABLE tasks ADD COLUMN IF NOT EXISTS goal_id UUID REFERENCES project_goals(id);
            ALTER TABLE tasks ADD COLUMN IF NOT EXISTS created_by VARCHAR DEFAULT 'human';

            -- Indexes
            CREATE INDEX IF NOT EXISTS idx_projects_status ON projects(status);
            CREATE INDEX IF NOT EXISTS idx_project_goals_project ON project_goals(project_id);
            CREATE INDEX IF NOT EXISTS idx_conversations_project ON conversations(project_id);
            CREATE INDEX IF NOT EXISTS idx_conversation_messages_conv ON conversation_messages(conversation_id);
            CREATE INDEX IF NOT EXISTS idx_agent_memory_project ON agent_memory(project_id, agent_role);
            CREATE INDEX IF NOT EXISTS idx_tasks_project ON tasks(project_id) WHERE project_id IS NOT NULL;
            """),

        (3, """
            -- Project phase tracking (Intake → Architecture → Executing → Complete)
            ALTER TABLE projects ADD COLUMN IF NOT EXISTS phase VARCHAR NOT NULL DEFAULT 'Intake';

            -- Link tasks to GitHub issues for traceability
            ALTER TABLE tasks ADD COLUMN IF NOT EXISTS github_issue_number INT;
            """),

        (4, """
            -- Persistent activity log for projects (survives page refresh)
            CREATE TABLE IF NOT EXISTS project_activity (
                id          UUID PRIMARY KEY,
                project_id  UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                level       VARCHAR NOT NULL DEFAULT 'info',
                agent_role  VARCHAR,
                message     TEXT NOT NULL,
                created_at  TIMESTAMP NOT NULL DEFAULT now()
            );

            CREATE INDEX IF NOT EXISTS idx_project_activity_project
                ON project_activity(project_id, created_at DESC);
            """),

        (5, """
            -- Store full NDJSON agent output for debugging and audit
            ALTER TABLE conversation_messages ADD COLUMN IF NOT EXISTS raw_output TEXT;
            ALTER TABLE runs ADD COLUMN IF NOT EXISTS agent_output TEXT;
            """),

        (6, """
            -- Phase approval gates: pending_phase holds the target phase awaiting user approval.
            -- settings stores per-project JSON config (e.g. architect_autonomous flag).
            ALTER TABLE projects ADD COLUMN IF NOT EXISTS pending_phase VARCHAR;
            ALTER TABLE projects ADD COLUMN IF NOT EXISTS settings TEXT NOT NULL DEFAULT '{}';
            """),

        (7, """
            -- Revision runs: source_branch points to an existing PR branch so the coder
            -- addresses review feedback on top of the current PR state rather than from main.
            ALTER TABLE tasks ADD COLUMN IF NOT EXISTS source_branch VARCHAR;
            CREATE INDEX IF NOT EXISTS idx_tasks_source_branch ON tasks(source_branch) WHERE source_branch IS NOT NULL;
            """),

        (8, """
            CREATE TABLE IF NOT EXISTS run_output_chunks (
                id          BIGSERIAL PRIMARY KEY,
                run_id      UUID NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
                seq         BIGINT NOT NULL,
                stream      VARCHAR(6) NOT NULL DEFAULT 'stdout',
                content     TEXT NOT NULL,
                created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
            );

            CREATE INDEX IF NOT EXISTS ix_run_output_chunks_run_seq ON run_output_chunks (run_id, seq);
            """),

        (9, """
            CREATE TABLE IF NOT EXISTS factory_settings (
                key         VARCHAR PRIMARY KEY,
                value       TEXT NOT NULL,
                updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            """),

        (10, """
            -- "thinking" is 8 chars; VARCHAR(6) caused 500s when PI emitted thinking_delta events
            ALTER TABLE run_output_chunks ALTER COLUMN stream TYPE VARCHAR(20);
            """),

        (11, """
            -- Rewind support: track which git commit each node produced,
            -- and link rewind runs back to their source.
            ALTER TABLE run_steps ADD COLUMN IF NOT EXISTS commit_sha VARCHAR;
            ALTER TABLE runs ADD COLUMN IF NOT EXISTS rewound_from_run_id UUID REFERENCES runs(id);
            ALTER TABLE runs ADD COLUMN IF NOT EXISTS rewind_to_sha VARCHAR;
            ALTER TABLE runs ADD COLUMN IF NOT EXISTS start_node VARCHAR;
            """),

        (12, """
            CREATE TABLE IF NOT EXISTS attention_items (
                id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                run_id          UUID NOT NULL,
                task_id         UUID NOT NULL,
                node            VARCHAR(100) NOT NULL,
                event_type      VARCHAR(50) NOT NULL,
                message         TEXT NOT NULL,
                metadata        JSONB,
                resolved        BOOLEAN NOT NULL DEFAULT FALSE,
                resolved_at     TIMESTAMPTZ,
                resolved_by     VARCHAR(100),
                created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
            );

            CREATE INDEX idx_attention_items_resolved ON attention_items (resolved, created_at DESC);
            CREATE INDEX idx_attention_items_task ON attention_items (task_id, resolved);
            """),

        (13, """
            CREATE TABLE IF NOT EXISTS quality_snapshots (
                id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                run_id                  UUID NOT NULL,
                task_id                 UUID NOT NULL,
                project_id              UUID,
                repo                    VARCHAR(255) NOT NULL,
                overall_score           FLOAT NOT NULL,
                avg_complexity          FLOAT NOT NULL,
                max_complexity          FLOAT NOT NULL,
                maintainability_index   FLOAT NOT NULL,
                total_violations        INT NOT NULL,
                violations              JSONB NOT NULL DEFAULT '[]',
                files_analyzed          INT NOT NULL,
                created_at              TIMESTAMPTZ NOT NULL DEFAULT now()
            );

            CREATE INDEX idx_quality_snapshots_project ON quality_snapshots (project_id, created_at DESC);
            CREATE INDEX idx_quality_snapshots_repo ON quality_snapshots (repo, created_at DESC);
            """),

        (14, """
            ALTER TABLE run_output_chunks ADD COLUMN IF NOT EXISTS node VARCHAR(100) NOT NULL DEFAULT '';
            """),

        (15, """
            -- Jira-style task keys: project-scoped sequential number displayed as {PREFIX}-{N}.
            -- project_key_counters tracks the next number per project.
            -- task_number is NULL for tasks with no project, or for pre-migration tasks.
            ALTER TABLE tasks ADD COLUMN IF NOT EXISTS task_number INT;

            CREATE TABLE IF NOT EXISTS project_key_counters (
                project_id  UUID PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
                next_number INT NOT NULL DEFAULT 1
            );

            -- Initialise existing tasks with sequential numbers per project
            WITH numbered AS (
                SELECT id, project_id,
                       ROW_NUMBER() OVER (PARTITION BY project_id ORDER BY created_at) AS rn
                FROM tasks
                WHERE project_id IS NOT NULL
            )
            UPDATE tasks t
            SET task_number = n.rn
            FROM numbered n
            WHERE t.id = n.id;

            -- Seed counters from current max
            INSERT INTO project_key_counters (project_id, next_number)
            SELECT project_id, COALESCE(MAX(task_number), 0) + 1
            FROM tasks
            WHERE project_id IS NOT NULL
            GROUP BY project_id
            ON CONFLICT (project_id) DO NOTHING;
            """),
        (16, """
            -- Gate waiting / classification persistence. Stores the reasons a
            -- step is paused (risk score, risk reasons, classification, PR URL)
            -- so a page refresh preserves the amber "waiting" state and the
            -- context that explains it.
            ALTER TABLE run_steps ADD COLUMN IF NOT EXISTS metadata JSONB;
            """),

        (17, """
            -- Temporal is now the authoritative source for run status.
            -- Status is derived on read via WorkflowHandle.DescribeAsync() so the
            -- column is redundant and was a source of stuck-run drift bugs.
            ALTER TABLE runs DROP COLUMN IF EXISTS status;
            """),
        (18, """
            -- Record which blueprint was active at the time the run started so
            -- the pipeline graph shows the topology that actually executed.
            ALTER TABLE runs ADD COLUMN IF NOT EXISTS blueprint VARCHAR(100);
            """),
        (19, """
            -- Snapshot the graph definition at run-start so historical runs always
            -- render against the topology that actually executed, not the current blueprint.
            ALTER TABLE runs ADD COLUMN IF NOT EXISTS graph_snapshot JSONB;
            """),
        (20, """
            -- Inline SDK node source storage. Users submit Python for ad-hoc nodes
            -- via the blueprint editor; the Python worker fetches bytes by reference
            -- at run start. 512KB cap enforced both in DB and client-side.
            CREATE TABLE IF NOT EXISTS run_inline_sources (
                reference   TEXT PRIMARY KEY,
                payload     BYTEA NOT NULL,
                size_bytes  INT GENERATED ALWAYS AS (octet_length(payload)) STORED,
                created_at  TIMESTAMP NOT NULL DEFAULT now(),
                CONSTRAINT inline_source_size_cap CHECK (octet_length(payload) <= 524288)
            );

            CREATE INDEX IF NOT EXISTS idx_run_inline_sources_created
                ON run_inline_sources (created_at);
            """),
        (21, """
            -- Log of inbound GitHub webhooks that reach the orchestrator. Operators use
            -- this to confirm whether a specific event (e.g. pr_closed + merged=true)
            -- actually arrived when something seems to have not happened.
            CREATE TABLE IF NOT EXISTS webhook_events (
                id              UUID PRIMARY KEY,
                delivery_id     VARCHAR NOT NULL UNIQUE,
                event_type      VARCHAR NOT NULL,
                action          VARCHAR,
                repo            VARCHAR,
                pr_number       INT,
                received_at     TIMESTAMP NOT NULL DEFAULT now(),
                handled         BOOLEAN NOT NULL DEFAULT false,
                handler_result  VARCHAR,
                payload         JSONB NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_webhook_events_repo_pr
                ON webhook_events (repo, pr_number);

            CREATE INDEX IF NOT EXISTS idx_webhook_events_received_at
                ON webhook_events (received_at DESC);
            """),
        (22, """
            -- Lifecycle parent/child run relationship. parent_run_id points at a
            -- lifecycle run; lifecycle_run_id is the self-id when the row IS a
            -- lifecycle run (top-level parent). lifecycle_node_id identifies which
            -- lifecycle graph node spawned this child.
            ALTER TABLE runs ADD COLUMN IF NOT EXISTS parent_run_id UUID REFERENCES runs(id);
            ALTER TABLE runs ADD COLUMN IF NOT EXISTS lifecycle_run_id UUID;
            ALTER TABLE runs ADD COLUMN IF NOT EXISTS lifecycle_node_id VARCHAR(100);
            ALTER TABLE runs ADD COLUMN IF NOT EXISTS failure_reason JSONB;

            CREATE INDEX IF NOT EXISTS idx_runs_parent_run_id
                ON runs (parent_run_id) WHERE parent_run_id IS NOT NULL;
            CREATE INDEX IF NOT EXISTS idx_runs_lifecycle_run_id
                ON runs (lifecycle_run_id) WHERE lifecycle_run_id IS NOT NULL;

            -- Tasks can be filed by a lifecycle run (provenance via source_run_id)
            -- or scheduled as a lifecycle (lifecycle_name coexists with blueprint).
            ALTER TABLE tasks ADD COLUMN IF NOT EXISTS lifecycle_name VARCHAR(100);
            ALTER TABLE tasks ADD COLUMN IF NOT EXISTS source_run_id UUID REFERENCES runs(id);

            CREATE INDEX IF NOT EXISTS idx_tasks_source_run_id
                ON tasks (source_run_id) WHERE source_run_id IS NOT NULL;

            -- Per-project trigger bindings. trigger_config is jsonb so each handler
            -- owns its own schema without migrations. concurrency_policy picks the
            -- Temporal workflow-ID strategy: serialize reuses the singleton id;
            -- cancel_in_progress reuses + cancels prior; allow_parallel appends a
            -- random suffix.
            CREATE TABLE IF NOT EXISTS project_lifecycle_triggers (
                id                    UUID PRIMARY KEY,
                project_id            UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                lifecycle_name        VARCHAR(100) NOT NULL,
                env_name              VARCHAR(50) NOT NULL,
                trigger_type          VARCHAR(50) NOT NULL,
                trigger_config        JSONB NOT NULL DEFAULT '{}'::jsonb,
                concurrency_policy    VARCHAR(30) NOT NULL DEFAULT 'serialize',
                approval_required     BOOLEAN NOT NULL DEFAULT false,
                is_active             BOOLEAN NOT NULL DEFAULT true,
                created_at            TIMESTAMP NOT NULL DEFAULT now(),
                updated_at            TIMESTAMP NOT NULL DEFAULT now(),
                CHECK (concurrency_policy IN ('serialize','cancel_in_progress','allow_parallel')),
                CHECK (trigger_type IN ('manual','branch_merge'))
            );

            CREATE INDEX IF NOT EXISTS idx_triggers_project_env
                ON project_lifecycle_triggers (project_id, env_name, is_active);
            CREATE INDEX IF NOT EXISTS idx_triggers_branch_merge
                ON project_lifecycle_triggers (trigger_type, is_active)
                WHERE trigger_type = 'branch_merge';
            """),

        (23, """
            -- Awaiting RunStatus + reverse lookup index for the cancel cascade.
            --
            -- The Awaiting value lives at the application layer (RunStatus enum) — runs.status
            -- is VARCHAR with no CHECK constraint, so no DDL is needed for the value itself.
            --
            -- Cascade-cancel walks tasks.source_run_id → runs.lifecycle_run_id; the supporting
            -- index was originally introduced alongside source_run_id in Migration 22. The
            -- IF NOT EXISTS re-statement here is intentional: it documents the dependency at
            -- the version boundary that introduces Awaiting, and is a no-op on databases that
            -- already passed Migration 22.
            CREATE INDEX IF NOT EXISTS idx_tasks_source_run_id
                ON tasks (source_run_id) WHERE source_run_id IS NOT NULL;
            """),

        (24, """
            -- Project loop cycle tracking. Each loop_cycle represents one iteration of a
            -- named improvement loop against a project. loop_phase_runs records the
            -- individual phase executions within that cycle so failures can be attributed
            -- to a specific phase and gate.
            CREATE TABLE IF NOT EXISTS loop_cycles (
                id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                loop_id          UUID NOT NULL,
                project_id       UUID NOT NULL,
                cycle_number     INT NOT NULL,
                snapshot_id      UUID NOT NULL,
                current_phase    TEXT,
                phase_results    JSONB NOT NULL DEFAULT '{}',
                feedback_payload JSONB,
                task_ids         UUID[] NOT NULL DEFAULT '{}',
                status           TEXT NOT NULL DEFAULT 'running',
                started_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
                completed_at     TIMESTAMPTZ,
                UNIQUE (loop_id, cycle_number)
            );

            CREATE TABLE IF NOT EXISTS loop_phase_runs (
                id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                cycle_id         UUID NOT NULL REFERENCES loop_cycles(id),
                phase_name       TEXT NOT NULL,
                phase_type       TEXT NOT NULL,
                environment      TEXT,
                agent_dispatches JSONB NOT NULL DEFAULT '[]',
                gate_result      JSONB,
                status           TEXT NOT NULL DEFAULT 'pending',
                started_at       TIMESTAMPTZ,
                completed_at     TIMESTAMPTZ
            );

            CREATE INDEX IF NOT EXISTS idx_loop_cycles_project ON loop_cycles (project_id, started_at DESC);
            CREATE INDEX IF NOT EXISTS idx_loop_cycles_loop_id ON loop_cycles (loop_id, cycle_number DESC);
            CREATE INDEX IF NOT EXISTS idx_loop_phase_runs_cycle ON loop_phase_runs (cycle_id, started_at);
            """),
        (25, """
            ALTER TABLE conversations ALTER COLUMN project_id DROP NOT NULL;
            """),
        (26, """
            CREATE TABLE IF NOT EXISTS epics (
                id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                project_id  UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                title       TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                status      TEXT NOT NULL DEFAULT 'Open',
                jira_epic_key TEXT,
                created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
                completed_at TIMESTAMPTZ,
                created_by  TEXT NOT NULL DEFAULT 'human'
            );

            CREATE INDEX IF NOT EXISTS idx_epics_project ON epics (project_id);
            CREATE UNIQUE INDEX IF NOT EXISTS idx_epics_jira_key ON epics (jira_epic_key) WHERE jira_epic_key IS NOT NULL;

            ALTER TABLE tasks ADD COLUMN IF NOT EXISTS jira_issue_key TEXT;
            ALTER TABLE tasks ADD COLUMN IF NOT EXISTS epic_id UUID REFERENCES epics(id) ON DELETE SET NULL;

            CREATE UNIQUE INDEX IF NOT EXISTS idx_tasks_jira_issue_key
                ON tasks (jira_issue_key) WHERE jira_issue_key IS NOT NULL AND source_branch IS NULL;

            CREATE INDEX IF NOT EXISTS idx_tasks_epic ON tasks (epic_id) WHERE epic_id IS NOT NULL;
            """),
        (27, """
            ALTER TABLE projects
              ADD COLUMN intake_mode TEXT NOT NULL DEFAULT 'Autonomous';

            CREATE TABLE grill_briefs (
                id              UUID PRIMARY KEY,
                project_id      UUID NOT NULL REFERENCES projects(id),
                jira_issue_key  TEXT NOT NULL,
                conversation_id UUID NOT NULL,
                brief_json      JSONB NOT NULL DEFAULT '{}',
                version         INT NOT NULL DEFAULT 1,
                status          TEXT NOT NULL DEFAULT 'Pending',
                created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
                finalized_at    TIMESTAMPTZ
            );

            CREATE INDEX ix_grill_briefs_project ON grill_briefs(project_id);
            CREATE INDEX ix_grill_briefs_jira_key ON grill_briefs(project_id, jira_issue_key, version);

            CREATE UNIQUE INDEX ux_grill_briefs_active ON grill_briefs(project_id, jira_issue_key)
                WHERE status IN ('Pending','Grilling','Finalized');

            ALTER TABLE tasks
              ADD COLUMN grill_brief_id UUID REFERENCES grill_briefs(id),
              ADD COLUMN brief_version_at_creation INT;
            """),
        (28, """
            -- Grill sandbox handle storage: conversations now carry a metadata blob
            -- so StartGrillHandler can persist the SandboxHandle without a separate table.
            ALTER TABLE conversations
              ADD COLUMN IF NOT EXISTS metadata JSONB;
            """),
        (29, """
            ALTER TABLE project_lifecycle_triggers
                DROP CONSTRAINT IF EXISTS project_lifecycle_triggers_trigger_type_check;
            ALTER TABLE project_lifecycle_triggers
                ADD CONSTRAINT project_lifecycle_triggers_trigger_type_check
                CHECK (trigger_type IN ('manual','branch_merge','jira_transition'));
            """),
        (30, """
            -- Plan A foundation: per-project pi pool sizing and stage-aware turn log.
            -- Pool config lives on `projects` because per-project settings already live there
            -- (see migrations 3, 6, 27 — pending_phase, settings, intake_mode).
            ALTER TABLE projects
                ADD COLUMN IF NOT EXISTS pi_pool_cap         INT NOT NULL DEFAULT 5,
                ADD COLUMN IF NOT EXISTS pi_idle_timeout_min INT NOT NULL DEFAULT 30;

            -- Stage-aware turn audit. Additive — does NOT replace conversation_messages in v1.
            -- Plan B may migrate the read path off conversation_messages once catalog nodes are wired.
            -- Partition key is created_at so we can drop old months without touching live partitions.
            CREATE TABLE IF NOT EXISTS conversation_turns (
                id              UUID NOT NULL,
                -- conversation_id has no FK: PostgreSQL partitioned tables cannot declare
                -- foreign key constraints on partition parent tables in PG < 17.
                -- Referential integrity enforced at application layer (ConversationTurnRepository
                -- always receives a valid conversation_id from ConversationProcessManager).
                conversation_id UUID NOT NULL,
                role            TEXT NOT NULL,
                stage           TEXT NOT NULL,
                speaker         TEXT NOT NULL,
                content         JSONB NOT NULL,
                created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
                PRIMARY KEY (id, created_at)
            ) PARTITION BY RANGE (created_at);

            -- A single default partition catches every row in v1. Once volume grows we
            -- pre-create monthly partitions and drop the default — that work belongs to
            -- a later plan, not Plan A.
            CREATE TABLE IF NOT EXISTS conversation_turns_default
                PARTITION OF conversation_turns DEFAULT;

            CREATE INDEX IF NOT EXISTS idx_conversation_turns_conv_created
                ON conversation_turns (conversation_id, created_at);
            """),
        (31, """
            -- Plan B foundation: intake artifacts (FR/ADR/brief/PRD/TDD/slices payloads),
            -- per-project FR-N sequencer, and Postgres-backed HITL approval store.

            -- artifact_type values map 1:1 to the spec's "primary_artifact" labels plus
            -- ADR drafts (which the grill agent emits independent of stage transitions).
            -- We do not enforce the values via CHECK because Plan E may add jira_refs;
            -- callers validate at the application layer (IntakeArtifactType enum).
            CREATE TABLE IF NOT EXISTS intake_artifacts (
                id              UUID PRIMARY KEY,
                -- conversation_id is the join key for stage-aware reads; no FK because
                -- conversation_turns is partitioned (see migration 30 comment).
                conversation_id UUID NOT NULL,
                project_id      UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                artifact_type   TEXT NOT NULL,
                -- version increments monotonically per (conversation_id, artifact_type)
                -- so the UI can show edit history and the agent can re-emit on revision.
                version         INT  NOT NULL,
                payload         JSONB NOT NULL,
                created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
            );

            CREATE UNIQUE INDEX IF NOT EXISTS ux_intake_artifacts_version
                ON intake_artifacts (conversation_id, artifact_type, version);

            CREATE INDEX IF NOT EXISTS idx_intake_artifacts_project
                ON intake_artifacts (project_id, artifact_type);

            -- FR sequencer is intentionally separate from project_key_counters because
            -- task numbering (PROJ-123) and Functional Requirement numbering (FR-7)
            -- evolve independently — a project may emit dozens of FRs before any tasks
            -- exist, and not every task corresponds to an FR.
            CREATE TABLE IF NOT EXISTS project_fr_counters (
                project_id  UUID PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
                next_number INT  NOT NULL DEFAULT 1
            );

            -- Postgres-backed approval store. node_id is the catalog node instance id
            -- inside a single lifecycle run, so the same node id can recur in different
            -- runs without collision. Composite PK enforces "one decision per gate."
            CREATE TABLE IF NOT EXISTS approval_decisions (
                lifecycle_run_id UUID NOT NULL,
                node_id          TEXT NOT NULL,
                status           TEXT NOT NULL,
                actor            TEXT NOT NULL,
                reason           TEXT,
                decided_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
                PRIMARY KEY (lifecycle_run_id, node_id)
            );
            """),
        (32, """
            -- Plan D: per-turn opaque artifact store for the visualization MCP.
            -- Distinct from intake_artifacts (Plan B): that table holds *structured*
            -- Brief/PRD/TDD/Slices JSON keyed by (conversation_id, artifact_type).
            -- conversation_artifacts holds *opaque file bytes* (PNG, JSON blob, mermaid,
            -- SVG) emitted during a single turn, so the bytes/caption/filename trio
            -- always lives next to the chat turn that produced it.
            CREATE TABLE IF NOT EXISTS conversation_artifacts (
                id              BIGSERIAL PRIMARY KEY,
                -- conversation_id and turn_id mirror the UUID primary keys used by
                -- conversations / conversation_turns (Plan A); FK is omitted because
                -- conversation_turns is partitioned (see migration 30 comment).
                conversation_id UUID NOT NULL,
                turn_id         UUID NOT NULL,
                -- kind narrows what the UI renderer expects: png|json|mermaid|svg.
                -- Application validates against ArtifactKind on insert; CHECK omitted
                -- so future kinds (gif, pdf) drop in without a migration.
                kind            TEXT NOT NULL,
                mime            TEXT NOT NULL,
                filename        TEXT NOT NULL,
                -- bytes ceiling enforced at the controller (ConversationArtifactsOptions.MaxBytes
                -- defaults to 1 MiB) — column is unbounded so a future per-tenant cap
                -- is a configuration change, not a schema change.
                bytes           BYTEA NOT NULL,
                caption         TEXT NOT NULL DEFAULT '',
                created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
            );

            CREATE INDEX IF NOT EXISTS idx_conv_artifacts_turn
                ON conversation_artifacts (turn_id, created_at);

            CREATE INDEX IF NOT EXISTS idx_conv_artifacts_conversation
                ON conversation_artifacts (conversation_id, created_at);
            """),
        (33, """
            -- Plan E retry queue. Plan B's jira_mirror node enqueues into this table
            -- via JiraMirrorClient.MirrorAsync; JiraMirrorReaperService drains it
            -- asynchronously so a slow or transient-failing Jira does not block the
            -- lifecycle from advancing into "mirrored" stage.
            --
            -- payload is the full MirrorPayload JSON (project key, slices, FRs, ADRs,
            -- conversation refs) so the reaper can replay the cascade without rejoining
            -- intake_artifacts. We accept the duplication because mirror is rare and
            -- the row is short-lived (deleted/archived once completed_at is set).
            --
            -- conversation_id is stored directly so the status endpoint can query
            -- pending rows by conversation without joining through tasks.
            CREATE TABLE IF NOT EXISTS pending_jira_mirror (
                id              BIGSERIAL PRIMARY KEY,
                task_id         UUID        NOT NULL REFERENCES tasks(id),
                conversation_id UUID        NOT NULL,
                payload         JSONB       NOT NULL,
                attempts        INT         NOT NULL DEFAULT 0,
                last_error      TEXT        NULL,
                next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
                completed_at    TIMESTAMPTZ NULL
            );

            -- Partial index keeps the reaper's claim query cheap regardless of how
            -- many rows have been completed and never archived.
            CREATE INDEX IF NOT EXISTS idx_pending_jira_mirror_due
                ON pending_jira_mirror (next_attempt_at)
                WHERE completed_at IS NULL;

            -- One mirror per task — re-enqueue is a no-op (Task 6 idempotency).
            CREATE UNIQUE INDEX IF NOT EXISTS ux_pending_jira_mirror_task_id
                ON pending_jira_mirror (task_id);

            -- Fast lookup for the status endpoint polling by conversation.
            CREATE INDEX IF NOT EXISTS idx_pending_jira_mirror_conv
                ON pending_jira_mirror (conversation_id)
                WHERE completed_at IS NULL;
            """),
        (34, """
-- Project intake surface decoupling. Wipes project-scoped state in
-- dependency order, then renames intake_mode → intake_surface and adds
-- jira_project_key. NEVER widen this DELETE list.

-- Break circular FKs before deleting: tasks↔runs, tasks→grill_briefs/goals/epics.
UPDATE tasks SET source_run_id = NULL, grill_brief_id = NULL, goal_id = NULL, epic_id = NULL;
UPDATE runs  SET parent_run_id = NULL, rewound_from_run_id = NULL;
-- Leaf rows first, then parents.
DELETE FROM run_steps;
DELETE FROM run_output_chunks;
DELETE FROM pending_jira_mirror;
DELETE FROM repo_claims;
DELETE FROM task_dependencies;
DELETE FROM webhook_events;
DELETE FROM attention_items;
DELETE FROM conversation_messages;
DELETE FROM conversation_turns;
DELETE FROM runs;
DELETE FROM grill_briefs;
DELETE FROM tasks;
DELETE FROM conversations;
DELETE FROM epics;
DELETE FROM intake_artifacts;
DELETE FROM agent_memory;
DELETE FROM project_activity;
DELETE FROM project_fr_counters;
DELETE FROM project_key_counters;
DELETE FROM project_lifecycle_triggers;
DELETE FROM project_repos;
DELETE FROM project_goals;
DELETE FROM projects;

ALTER TABLE projects RENAME COLUMN intake_mode TO intake_surface;
ALTER TABLE projects ALTER COLUMN intake_surface SET DEFAULT 'Terminal';
ALTER TABLE projects ADD COLUMN jira_project_key TEXT;
"""),
        (35, """
-- TOMBSTONE (PH6): loop_templates, loop_template_versions, and project_loops are
-- owned by context-service (migrations 027/029/030). The orchestrator no longer
-- DDLs them — IF NOT EXISTS here silently discarded the boot-race loser and hid
-- DDL drift. Test schema lives in Tests.Integration/Fixtures/SharedTablesSchema.sql.
SELECT 1;
"""),
        (36, """
-- TOMBSTONE (PH6): platform_settings is owned by context-service (migration 030).
SELECT 1;
"""),
        (37, """
-- TOMBSTONE (PH6): intake_tasks is owned by context-service (migration 031).
SELECT 1;
"""),
        (38, """
            -- SP1: rename agent_dispatches to lifecycle_dispatches (LifecycleResult shape).
            -- Add pending_reason marker for phases that previously declared agents= and
            -- now ship as gate-only checkpoints until SP2 wraps the agent roles as
            -- canned single-node lifecycles. Column drops to NULL when SP2 ships.
            ALTER TABLE loop_phase_runs RENAME COLUMN agent_dispatches TO lifecycle_dispatches;
            ALTER TABLE loop_phase_runs ADD COLUMN IF NOT EXISTS pending_reason TEXT;
            """),
        (39, """
            -- SP3a: Per-phase task scoping for AllTasksCompletedGate.
            -- phase_name is nullable because tasks created outside walker phase context
            -- (Jira webhooks, legacy seeds) should not be forced to invent a phase. The
            -- gate's query filters on phase_name = X, so NULL rows do not pollute counts.
            ALTER TABLE tasks ADD COLUMN IF NOT EXISTS phase_name VARCHAR(64) NULL;

            CREATE INDEX IF NOT EXISTS idx_tasks_project_phase
                ON tasks (project_id, phase_name);
            """),
        (40, """
            -- Composition core Gear 2: a finished run names the pin that produced it.
            -- Without this, "the same pin down both paths" is asserted from an operator's
            -- notes rather than read back from the system (design §3).
            --
            -- NO FOREIGN KEY to pins(id), deliberately: pins is migrated by
            -- context-service's own runner and runs by this one, with no ordering
            -- between them. An FK would make orchestrator startup fail whenever it
            -- migrates first -- a deploy-order dependency between two independently
            -- deployable services, traded for integrity on a column whose only writer
            -- is the code path that just cut the pin.
            ALTER TABLE runs ADD COLUMN IF NOT EXISTS pin_id UUID;
            ALTER TABLE runs ADD COLUMN IF NOT EXISTS pin_content_hash TEXT;
            """),
        (41, """
            -- Composition core Gear 2: which Temporal workflow backs this run.
            -- pin_id (migration 40) is provenance -- which pin produced the run -- and is
            -- stamped on both paths once a compiled run can itself carry a loop ref, so it
            -- cannot answer "which workflow do I signal". execution_path is written once,
            -- by the workflow that actually ran (RunWorkflowIdResolver), never inferred.
            --
            -- DEFAULT 'compiled' is honest backfill, not a fiction: every run that predates
            -- this column factually ran "blueprint-{runId}" -- the interpreted path did not
            -- exist yet.
            ALTER TABLE runs ADD COLUMN IF NOT EXISTS execution_path TEXT NOT NULL DEFAULT 'compiled';
            """),
        (42, """
            -- Composition core Gear 2: the run-level dropped-event count, persisted for
            -- real instead of the differential gate deriving a proxy from run_steps.
            -- Both paths already compute this in-process (compiled:
            -- factory/temporal_workflow.py's self._dropped_events; interpreted:
            -- LoopCycleResult.DroppedEvents) but never wrote it down. A run_steps-derived
            -- proxy is read from a store that shares no fate with the Redis event stream,
            -- so it cannot observe event loss at all -- the same blindness the workflow's
            -- own comment records discarding when a Redis-side counter was tried
            -- (factory/publisher.py's module docstring).
            --
            -- Nullable, no default: unlike execution_path (migration 41), "0" is not a
            -- fact about every historical run -- it is a measurement nobody took before
            -- this column existed. DEFAULT 0 would assert "this run definitely lost zero
            -- events" for runs where the count was simply never recorded. NULL means
            -- "not measured", which is the honest backfill; a real 0 (recorded from here
            -- forward) still means "measured, and zero".
            ALTER TABLE runs ADD COLUMN IF NOT EXISTS dropped_events INTEGER;
            """),
        (43, """
            -- Composition core slice 5: how many cycles a run completed, and why it
            -- stopped. A run that converged and a run that burned its budget are the
            -- two outcomes an operator most needs to tell apart, and from outside the
            -- workflow they are identical -- the terminator's decision lives in
            -- workflow state, which trims.
            --
            -- Nullable, no default, for the same reason migration 42 gave: "0 cycles"
            -- is a measurement, not a fact about every historical run. NULL means "not
            -- measured"; a real 0 means "measured, and zero". A compiled run legitimately
            -- has no cycle count -- it walks the graph once and repeat is not a concept
            -- on that path.
            ALTER TABLE runs ADD COLUMN IF NOT EXISTS cycles_completed INTEGER;
            ALTER TABLE runs ADD COLUMN IF NOT EXISTS termination_reason TEXT;
            """),
        (44, """
            -- Composition core: a Cycle is a declared noun in the execution model with
            -- no persisted record. `runs` cannot absorb it -- a run is deliberately one
            -- row across all its cycles (LoopRunWorkflow.cs:60-62) -- so a repeating run
            -- reports a single outcome for N passes, and which pass converged, which
            -- burned budget, and which crashed is not answerable from SQL.
            --
            -- Named run_cycles, not loop_cycles: migration 24's loop_cycles belongs to
            -- the strangled ProjectLoopWorkflow and still exists.
            CREATE TABLE IF NOT EXISTS run_cycles (
                id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                run_id             UUID NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
                cycle_number       INT NOT NULL,
                -- CycleStatus: 'ok' | 'failed'. The outcome, never the cause.
                status             TEXT NOT NULL,
                -- Bounded set: converged:<metric> | max_cycles_reached | cycle_crashed
                -- | cycle_failed. runs.termination_reason today also holds free-text
                -- failure sentences, because StopLoop(FinalStatus, Reason) is flattened
                -- into one string at the persistence boundary. This column holds the
                -- token only; the sentence goes to `error` below.
                termination_reason TEXT,
                -- Free text, and only when status = 'failed'.
                error              TEXT,
                terminal_node      TEXT,
                -- The declared output the convergence terminator measured, and the value
                -- it measured. ConvergenceTerminator already computes this
                -- (ConvergenceTerminator.cs:47) and PinCycleTermination.NextHistory
                -- already appends it; the history dies at the ContinueAsNew boundary,
                -- so persisting it costs no new computation. NULL when the loop has no
                -- convergence terminator.
                convergence_metric TEXT,
                convergence_value  DOUBLE PRECISION,
                dropped_events     INT NOT NULL DEFAULT 0,
                started_at         TIMESTAMP NOT NULL,
                completed_at       TIMESTAMP
            );

            -- Makes the per-cycle write idempotent. Temporal replays workflow code and
            -- retries activities; without this key a redelivered write doubles a cycle,
            -- and the resulting count is wrong in the direction that reads as "more work
            -- happened". The constraint is the guard -- a read-then-write existence
            -- check races.
            CREATE UNIQUE INDEX IF NOT EXISTS ix_run_cycles_run_cycle
                ON run_cycles (run_id, cycle_number);

            -- Which pass a step belonged to. Today a 3-cycle run stores coder, commit,
            -- pr, classify_pr three times over with nothing but started_at ordering to
            -- attribute them, so cycle membership is reconstructed by inferring
            -- timestamp gaps.
            --
            -- Nullable with no default, for the reason migrations 42 and 43 give: the
            -- compiled path has no cycles at all, so NULL is the honest value -- a real
            -- distinction, not a missing measurement. DEFAULT 0 would assert every
            -- historical step belonged to a cycle 0 that never existed.
            ALTER TABLE run_steps ADD COLUMN IF NOT EXISTS cycle_number INTEGER;
            """),
        (45, """
            -- Slice 6a: the Attachment tier. A Trigger attaches an exact Loop version to a
            -- project; it never owns a graph (that was project_loops' def-is-instance wart).
            -- project_lifecycle_triggers stays untouched until slice 7 imports its rows.
            CREATE TABLE IF NOT EXISTS triggers (
                id          UUID PRIMARY KEY,
                project_id  UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                name        TEXT NOT NULL,
                loop_ref    TEXT NOT NULL,
                repo        TEXT NOT NULL,
                bindings    JSONB NOT NULL,
                firing      JSONB NOT NULL,
                state       TEXT NOT NULL CHECK (state IN ('active','paused')),
                approval    TEXT NOT NULL CHECK (approval IN ('none','before_start')),
                -- No cancel_in_progress: cancelling a Loop mid-cycle strands branches/PRs.
                concurrency TEXT NOT NULL CHECK (concurrency IN ('serialize','allow_parallel')),
                created_at  TIMESTAMP NOT NULL DEFAULT now(),
                updated_at  TIMESTAMP NOT NULL DEFAULT now(),
                UNIQUE (project_id, name)
            );
            CREATE INDEX IF NOT EXISTS ix_triggers_firing_kind ON triggers ((firing->>'kind'));

            -- One row per event that reached a Trigger, so no event leaves without a record.
            CREATE TABLE IF NOT EXISTS trigger_firings (
                id             UUID PRIMARY KEY,
                trigger_id     UUID NOT NULL REFERENCES triggers(id) ON DELETE CASCADE,
                received_at    TIMESTAMP NOT NULL DEFAULT now(),
                source         TEXT NOT NULL,
                -- Senders retry; a retried delivery must not become a second firing.
                dedupe_key     TEXT NOT NULL,
                event_payload  JSONB NOT NULL,
                outcome        TEXT NOT NULL CHECK (outcome IN ('pending','awaiting_approval','started','coalesced',
                                   'superseded','skipped_paused','rejected_payload','rejected_by_approver','dispatch_failed')),
                outcome_detail TEXT,
                superseded_by  UUID REFERENCES trigger_firings(id) ON DELETE SET NULL,
                run_id         UUID REFERENCES runs(id) ON DELETE SET NULL,
                decided_at     TIMESTAMP,
                UNIQUE (trigger_id, dedupe_key)
            );
            CREATE INDEX IF NOT EXISTS ix_trigger_firings_recent ON trigger_firings (trigger_id, received_at DESC);

            -- Distinguishes "no events arriving" (webhook not configured) from "events
            -- arriving but matching no Trigger" — a valid Trigger that never fires is otherwise invisible.
            CREATE TABLE IF NOT EXISTS webhook_event_receipts (
                source_key       TEXT NOT NULL,
                event_kind       TEXT NOT NULL,
                last_received_at TIMESTAMP NOT NULL,
                PRIMARY KEY (source_key, event_kind)
            );
            """),
        (46, """
            -- The orphan sweep releases a Running task with no run as Failed without asking
            -- Temporal, so its verdict is a guess: a workflow that starts late (worker down or
            -- saturated) must be able to take the task back. Set by the sweep, cleared whenever
            -- the task leaves Failed; a run row created for a task still marked revives it.
            ALTER TABLE tasks ADD COLUMN IF NOT EXISTS orphan_released_at TIMESTAMP NULL;
            """),
        (47, """
            -- Which submission's BeginSubmittedRunAsync last made the task Running. A submission
            -- whose run then does not start restores the task only while this is still its own:
            -- once the task has left Running and been claimed (or revived), the column is cleared,
            -- so a stale restore can never overwrite another actor's live Running.
            ALTER TABLE tasks ADD COLUMN IF NOT EXISTS submission_id UUID NULL;
            """),
        (48, """
            -- One claim token for every write into Running, not only a submission's Begin: the
            -- scheduler's claim, a submission's Begin (its submission id) and an orphan revival
            -- each set a fresh one, and each run row records the claim it was made under. A
            -- recovery then releases a task only while it is still under its run's claim, so a
            -- task requeued and claimed again is never released with an old run's outcome.
            -- Renamed, not added beside: submission_id was already this token for one writer,
            -- and two tokens could disagree.
            ALTER TABLE tasks RENAME COLUMN submission_id TO claim_id;
            ALTER TABLE runs ADD COLUMN IF NOT EXISTS claim_id UUID NULL;
            """),
        (49, """
            -- The Trigger firing whose run a task is. Such a task is re-run by re-firing its
            -- Trigger, never by a requeue (the firing records one run, which its Trigger's
            -- workflow watches), so every requeue refuses it. A column, not "a firing row has
            -- this task's id": a deleted Trigger's firings cascade away while the task remains.
            -- No FK for the same reason. No backfill: no deployed database has firing tasks yet.
            ALTER TABLE tasks ADD COLUMN IF NOT EXISTS trigger_firing_id UUID NULL;
            """),
        (50, """
            -- A rewind whose start Temporal could neither confirm nor deny may be live, so it is
            -- recorded: an open row (completed_at NULL, so the orphan sweep keeps its task) marked
            -- unsettled until the monitor asks Temporal again. A marker, not a run status: runs
            -- have no status column (it is derived), and the row is otherwise exactly the run it
            -- would be if started -- its claim, its deterministic workflow id -- so a rewind that
            -- did start finds it and releases through it. The prior status and orphan mark are
            -- what giving the task back needs if Temporal says the rewind never started.
            ALTER TABLE runs ADD COLUMN IF NOT EXISTS start_unsettled_at TIMESTAMP NULL;
            ALTER TABLE runs ADD COLUMN IF NOT EXISTS unsettled_task_prior_status TEXT NULL;
            ALTER TABLE runs ADD COLUMN IF NOT EXISTS unsettled_task_orphan_mark TIMESTAMP NULL;
            """),
        (51, """
            -- Settling an unsettled rewind start is a lease, not a clear: the settler (the monitor,
            -- a cancel) takes it, does the settling, and only its completion clears
            -- start_unsettled_at together with the lease. A failure, a shutdown or a crash part-way
            -- leaves the row unsettled; a lease older than its timeout is taken again. Clearing the
            -- marker first had made any such interruption turn the rewind into an ordinary open
            -- run that nothing would ever settle.
            ALTER TABLE runs ADD COLUMN IF NOT EXISTS settling_at TIMESTAMP NULL;
            ALTER TABLE runs ADD COLUMN IF NOT EXISTS settling_by UUID NULL;
            """),
        (52, """
            -- A cancel of an unsettled rewind records its intent under the settle lease before it
            -- touches Temporal: CancelGiveBack (a run cancel: the task goes back to the source) or
            -- CancelTask (a task cancel: the task ends Cancelled). Whoever finishes the settlement
            -- -- the cancel, or the monitor after an interrupted cancel -- finishes it as that
            -- cancel and never as a started rewind, which would supersede (kill) the source.
            ALTER TABLE runs ADD COLUMN IF NOT EXISTS settle_intent TEXT NULL;
            """),
        (53, """
            -- A cancel asked for by a signal that will not come again (GitHub does not redeliver
            -- a PR-closed webhook the orchestrator answered) and that could not be carried out at
            -- the time: recorded on the run it concerns, so the monitor carries it out. On the row,
            -- not a queue: the intent belongs to one run and ends with it.
            ALTER TABLE runs ADD COLUMN IF NOT EXISTS cancel_pending_at TIMESTAMP NULL;
            ALTER TABLE runs ADD COLUMN IF NOT EXISTS cancel_pending_reason TEXT NULL;
            """),
        (54, """
            -- A pending cancel that has kept failing past its ceiling is escalated once: an Error
            -- and this marker, visible on the run, so a cancel that cannot be carried out is seen
            -- by an operator rather than warned about every monitor cycle forever. It is still
            -- retried, and cleared with the pending cancel once done.
            ALTER TABLE runs ADD COLUMN IF NOT EXISTS cancel_escalated_at TIMESTAMP NULL;
            """),
        (55, """
            -- Scorched-earth Postgres ACID cycle-lease walker + Trigger runtime + legacy drops.
            ALTER TABLE tasks ADD COLUMN IF NOT EXISTS loop_ref TEXT;
            ALTER TABLE tasks ADD COLUMN IF NOT EXISTS loop_params_json JSONB;
            ALTER TABLE tasks DROP COLUMN IF EXISTS blueprint;
            ALTER TABLE tasks DROP COLUMN IF EXISTS epic_id;
            ALTER TABLE tasks DROP COLUMN IF EXISTS grill_brief_id;
            ALTER TABLE tasks DROP COLUMN IF EXISTS brief_version_at_creation;
            ALTER TABLE tasks DROP COLUMN IF EXISTS lifecycle_name;

            ALTER TABLE runs ADD COLUMN IF NOT EXISTS status TEXT;
            UPDATE runs
               SET status = CASE
                   WHEN completed_at IS NULL THEN 'running'
                   WHEN error IS NOT NULL THEN 'failed'
                   ELSE 'completed'
               END
             WHERE status IS NULL;
            ALTER TABLE runs ALTER COLUMN status SET DEFAULT 'queued';
            ALTER TABLE runs ALTER COLUMN status SET NOT NULL;
            ALTER TABLE runs DROP CONSTRAINT IF EXISTS runs_status_check;
            ALTER TABLE runs ADD CONSTRAINT runs_status_check
                CHECK (status IN ('queued','running','waiting_gate','completed','failed','cancelled'));
            CREATE INDEX IF NOT EXISTS ix_runs_status ON runs (status);

            ALTER TABLE runs DROP COLUMN IF EXISTS blueprint;
            ALTER TABLE runs DROP COLUMN IF EXISTS execution_path;
            ALTER TABLE runs DROP COLUMN IF EXISTS lifecycle_run_id;
            ALTER TABLE runs DROP COLUMN IF EXISTS lifecycle_node_id;
            ALTER TABLE runs DROP COLUMN IF EXISTS start_unsettled_at;
            ALTER TABLE runs DROP COLUMN IF EXISTS unsettled_task_prior_status;
            ALTER TABLE runs DROP COLUMN IF EXISTS unsettled_task_orphan_mark;
            ALTER TABLE runs DROP COLUMN IF EXISTS settling_at;
            ALTER TABLE runs DROP COLUMN IF EXISTS settling_by;
            ALTER TABLE runs DROP COLUMN IF EXISTS settle_intent;
            ALTER TABLE runs DROP COLUMN IF EXISTS cancel_pending_at;
            ALTER TABLE runs DROP COLUMN IF EXISTS cancel_pending_reason;
            ALTER TABLE runs DROP COLUMN IF EXISTS cancel_escalated_at;

            ALTER TABLE run_cycles DROP CONSTRAINT IF EXISTS run_cycles_status_check;
            ALTER TABLE run_cycles ADD CONSTRAINT run_cycles_status_check
                CHECK (status IN ('queued','running','waiting_gate','ok','failed','cancelled'));
            ALTER TABLE run_cycles ADD COLUMN IF NOT EXISTS current_node_id TEXT NULL;
            ALTER TABLE run_cycles ADD COLUMN IF NOT EXISTS state_json JSONB NOT NULL DEFAULT '{}'::jsonb;
            ALTER TABLE run_cycles ADD COLUMN IF NOT EXISTS carry_json JSONB NOT NULL DEFAULT '{}'::jsonb;
            ALTER TABLE run_cycles ADD COLUMN IF NOT EXISTS node_sequence JSONB NOT NULL DEFAULT '[]'::jsonb;
            ALTER TABLE run_cycles ADD COLUMN IF NOT EXISTS lease_owner TEXT NULL;
            ALTER TABLE run_cycles ADD COLUMN IF NOT EXISTS lease_token UUID NULL;
            ALTER TABLE run_cycles ADD COLUMN IF NOT EXISTS lease_expires_at TIMESTAMP NULL;
            ALTER TABLE run_cycles ADD COLUMN IF NOT EXISTS lease_attempts INT NOT NULL DEFAULT 0;

            CREATE INDEX IF NOT EXISTS ix_run_cycles_queued
                ON run_cycles (started_at, cycle_number) WHERE status = 'queued';
            CREATE INDEX IF NOT EXISTS ix_run_cycles_lease_expires
                ON run_cycles (lease_expires_at) WHERE status = 'running';

            ALTER TABLE triggers ADD COLUMN IF NOT EXISTS runtime_json JSONB NOT NULL
                DEFAULT '{"in_flight":[],"pending_firing_id":null,"awaiting_approval":[],"pending_approved":false}'::jsonb;
            ALTER TABLE triggers ADD COLUMN IF NOT EXISTS runtime_updated_at TIMESTAMP NOT NULL DEFAULT now();

            DROP TABLE IF EXISTS loop_phase_runs;
            DROP TABLE IF EXISTS loop_cycles;
            DROP TABLE IF EXISTS project_lifecycle_triggers;
            DROP TABLE IF EXISTS grill_briefs CASCADE;
            DROP TABLE IF EXISTS epics CASCADE;
            DROP TABLE IF EXISTS intake_artifacts CASCADE;
            DROP TABLE IF EXISTS project_fr_counters CASCADE;
            """),
        (56, """
            -- Per-project default loop, slot overrides, and Jira intake filter configuration.
            ALTER TABLE projects ADD COLUMN IF NOT EXISTS default_loop_ref TEXT NULL;
            ALTER TABLE projects ADD COLUMN IF NOT EXISTS slot_overrides_json JSONB NOT NULL DEFAULT '{}'::jsonb;
            ALTER TABLE projects ADD COLUMN IF NOT EXISTS intake_filter_json JSONB NOT NULL DEFAULT '{}'::jsonb;
            """),
        (57, """
            -- Why a task failed without ever getting a run (its loop could not be pinned).
            ALTER TABLE tasks ADD COLUMN IF NOT EXISTS failure_reason TEXT NULL;
            """),
        (58, """
            -- The failure a worker reported after it had already lost its lease. The completion is
            -- rightly rejected, but the reason must survive to name the cause if the run is then failed.
            ALTER TABLE run_cycles ADD COLUMN IF NOT EXISTS rejected_failure TEXT NULL;
            """),
        (59, BackfillAttentionRunIdsSql),
        (60, """
            -- The run cycle that produced each output chunk; NULL for chunks stored before this was recorded.
            ALTER TABLE run_output_chunks ADD COLUMN IF NOT EXISTS cycle_number INT NULL;
            """),
        (61, """
            -- The Project Lead / Intake / Architect chat flow is gone; only the Workbench Copilot
            -- and the Terminal use conversations now. conversation_turns and conversation_artifacts
            -- carry no FK to conversations (conversation_turns is partitioned), so they go first;
            -- conversation_messages cascades from conversations.
            DELETE FROM conversation_artifacts WHERE conversation_id IN
                (SELECT id FROM conversations WHERE agent_role IN ('project_lead', 'intake', 'architect'));
            DELETE FROM conversation_turns WHERE conversation_id IN
                (SELECT id FROM conversations WHERE agent_role IN ('project_lead', 'intake', 'architect'));
            DELETE FROM conversations WHERE agent_role IN ('project_lead', 'intake', 'architect');

            DROP TABLE IF EXISTS agent_memory;

            ALTER TABLE projects DROP COLUMN IF EXISTS phase;
            ALTER TABLE projects DROP COLUMN IF EXISTS pending_phase;
            ALTER TABLE projects DROP COLUMN IF EXISTS intake_surface;

            -- settings is a TEXT column holding a JSON object.
            UPDATE projects
               SET settings = (settings::jsonb - 'intake_requirements')::text
             WHERE settings LIKE '%intake_requirements%';
            """),
        (62, """
            -- The turn visualizer (agent-emitted PNG/JSON/mermaid artifacts) was only enabled for
            -- analyst roles that no longer exist, so nothing writes or serves these rows.
            DROP TABLE IF EXISTS conversation_artifacts;
            """),
        (63, """
            -- conversation_turns was written on every Copilot turn and read by nothing; prompt
            -- history comes from conversation_messages. CASCADE removes the default partition.
            DROP TABLE IF EXISTS conversation_turns_default;
            DROP TABLE IF EXISTS conversation_turns CASCADE;
            """),
        (64, """
            -- Run-time engine choice: the project default is the second level of the precedence;
            -- the platform defaults (third level) are settings rows, never constants in code.
            ALTER TABLE projects ADD COLUMN IF NOT EXISTS default_engine TEXT NULL;
            """ + SeedPlacementSettingsSql),
        (65, """
            -- The sandbox a failed run left for a person to take over, and when it is deleted.
            -- Both NULL means nothing is kept; release clears both.
            ALTER TABLE runs ADD COLUMN IF NOT EXISTS kept_sandbox_name TEXT NULL;
            ALTER TABLE runs ADD COLUMN IF NOT EXISTS kept_sandbox_expires_at TIMESTAMPTZ NULL;
            """),
    ];
}
