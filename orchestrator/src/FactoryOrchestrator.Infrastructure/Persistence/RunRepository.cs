using System.Collections.Immutable;
using System.Data;
using CSharpFunctionalExtensions;
using Dapper;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Npgsql;

namespace FactoryOrchestrator.Infrastructure.Persistence;

/// <summary>
/// Maps RunStatus parameters to runs.status wire strings ("waiting_gate"). Note: Dapper's
/// QueryAsync&lt;Run&gt; parses enum properties via Enum.Parse directly rather than calling a
/// TypeHandler, so SELECTs normalize multi-word wire tokens in <see cref="RunRepository.RunColumns"/>.
/// </summary>
public sealed class RunStatusTypeHandler : SqlMapper.TypeHandler<RunStatus>
{
    public override void SetValue(IDbDataParameter parameter, RunStatus value)
    {
        parameter.DbType = DbType.String;
        parameter.Value = RunStatusWire.ToWire(value);
    }

    public override RunStatus Parse(object value) =>
        RunStatusWire.Parse((string)value).Value;
}

public class RunRepository(NpgsqlDataSource dataSource) : IRunRepository, ITaskRunLookup
{
    static RunRepository() => SqlMapper.AddTypeHandler(new RunStatusTypeHandler());

    // Dapper bypasses TypeHandlers when hydrating enum properties and calls Enum.Parse(..., true),
    // which rejects "waiting_gate". Translating the multi-word wire token here keeps Run.Status a
    // clean enum without duplicating a 23-field row DTO.
    public const string RunColumns = """
        r.id, r.task_id, r.claim_id,
        CASE r.status WHEN 'waiting_gate' THEN 'WaitingGate' ELSE r.status END AS status,
        r.attempt, r.pr_url, r.error, r.process_id, r.container_id, r.started_at, r.completed_at,
        r.agent_output, r.graph_snapshot::text AS graph_snapshot, r.rewound_from_run_id,
        r.rewind_to_sha, r.start_node, r.parent_run_id, r.pin_id, r.pin_content_hash,
        r.dropped_events, r.cycles_completed, r.termination_reason,
        r.failure_reason::text AS failure_reason,
        r.kept_sandbox_name, r.kept_sandbox_expires_at
        """;

    public const string CyclesSql = """
        SELECT run_id AS RunId, cycle_number AS CycleNumber, status AS Status,
               termination_reason AS TerminationReason, error AS Error,
               terminal_node AS TerminalNode, convergence_metric AS ConvergenceMetric,
               convergence_value AS ConvergenceValue, dropped_events AS DroppedEvents,
               started_at AS StartedAt, completed_at AS CompletedAt,
               current_node_id AS CurrentNodeId, state_json::text AS StateJson,
               node_sequence::text AS NodeSequence, lease_owner AS LeaseOwner,
               lease_token AS LeaseToken, lease_expires_at AS LeaseExpiresAt,
               lease_attempts AS LeaseAttempts
          FROM run_cycles
         WHERE run_id = @runId
         ORDER BY cycle_number
        """;

    private NpgsqlConnection Connect() => dataSource.CreateConnection();

    public async Task<Maybe<Run>> GetByIdAsync(Guid id, CancellationToken ct = default)
    {
        await using var conn = Connect();
        var run = await conn.QuerySingleOrDefaultAsync<Run>(
            $"SELECT {RunColumns} FROM runs r WHERE r.id = @id", new { id });

        if (run is null)
            return Maybe<Run>.None;

        run.Steps = (await conn.QueryAsync<RunStep>(
            "SELECT * FROM run_steps WHERE run_id = @id ORDER BY started_at", new { id })).ToList();

        return Maybe<Run>.From(run);
    }

    public async Task<IReadOnlyList<Run>> ListAsync(
        Guid? taskId = null, CancellationToken ct = default)
    {
        await using var conn = Connect();
        var sql = $"SELECT {RunColumns} FROM runs r WHERE 1=1";
        var p = new DynamicParameters();

        if (taskId.HasValue) { sql += " AND r.task_id = @taskId"; p.Add("taskId", taskId.Value); }

        sql += " ORDER BY r.started_at DESC";
        var results = await conn.QueryAsync<Run>(new CommandDefinition(sql, p, cancellationToken: ct));
        return results.ToList();
    }

    private const string PagedRunsFromSql = "FROM runs r LEFT JOIN tasks t ON t.id = r.task_id";

    private const string PagedRunsSearchClause = """
        AND (r.id::text ILIKE @SearchPattern
          OR COALESCE(t.source_branch, '') ILIKE @SearchPattern
          OR COALESCE(t.loop_params_json->>'branch', '') ILIKE @SearchPattern
          OR COALESCE(t.loop_ref, '') ILIKE @SearchPattern
          OR COALESCE(t.repo, '') ILIKE @SearchPattern
          OR COALESCE(r.pr_url, '') ILIKE @SearchPattern
          OR COALESCE(r.error, '') ILIKE @SearchPattern
          OR COALESCE(r.termination_reason, '') ILIKE @SearchPattern
          OR COALESCE(r.failure_reason::text, '') ILIKE @SearchPattern
          OR COALESCE(t.title, '') ILIKE @SearchPattern
          OR COALESCE(t.description, '') ILIKE @SearchPattern)
        """;

    public async Task<(IReadOnlyList<Run> Items, int Total)> ListPagedAsync(
        Guid? taskId = null,
        RunStatus? status = null,
        int limit = 25,
        int offset = 0,
        Guid? projectId = null,
        string? loopRef = null,
        string? search = null,
        CancellationToken ct = default)
    {
        await using var conn = Connect();
        var (where, parameters) = BuildPagedQueryParameters(taskId, status, limit, offset, projectId, loopRef, search);
        var countSql = $"SELECT COUNT(*) {PagedRunsFromSql} {where}";
        var pageSql = $"SELECT {RunColumns} {PagedRunsFromSql} {where} ORDER BY r.started_at DESC LIMIT @Limit OFFSET @Offset";
        var total = await conn.ExecuteScalarAsync<int>(new CommandDefinition(countSql, parameters, cancellationToken: ct));
        var items = await conn.QueryAsync<Run>(new CommandDefinition(pageSql, parameters, cancellationToken: ct));
        return (items.ToList(), total);
    }

    public static (string WhereSql, DynamicParameters Parameters) BuildPagedQueryParameters(
        Guid? taskId, RunStatus? status, int limit, int offset, Guid? projectId, string? loopRef, string? search)
    {
        var where = "WHERE 1=1";
        var p = new DynamicParameters();
        p.Add("Limit", limit);
        p.Add("Offset", offset);
        if (taskId.HasValue) { where += " AND r.task_id = @TaskId"; p.Add("TaskId", taskId.Value); }
        if (status is { } wanted) { where += " AND r.status = @Status"; p.Add("Status", RunStatusWire.ToWire(wanted)); }
        if (projectId.HasValue) { where += " AND t.project_id = @ProjectId"; p.Add("ProjectId", projectId.Value); }
        where = AppendTextFilters(where, p, loopRef, search);
        return (where, p);
    }

    private static string AppendTextFilters(string where, DynamicParameters p, string? loopRef, string? search)
    {
        if (!string.IsNullOrWhiteSpace(loopRef))
        {
            var trimmedLoop = loopRef.Trim();
            where += " AND (t.loop_ref = @LoopRef OR t.loop_ref LIKE @LoopPrefix)";
            p.Add("LoopRef", trimmedLoop);
            p.Add("LoopPrefix", $"{trimmedLoop}@%");
        }
        if (!string.IsNullOrWhiteSpace(search))
        {
            where += " " + PagedRunsSearchClause;
            p.Add("SearchPattern", $"%{search.Trim()}%");
        }
        return where;
    }

    public async Task<IReadOnlyList<Run>> ListByStatusAsync(RunStatus status, CancellationToken ct = default)
    {
        await using var conn = Connect();
        var runs = await conn.QueryAsync<Run>(new CommandDefinition(
            $"SELECT {RunColumns} FROM runs r WHERE r.status = @status ORDER BY r.started_at",
            new { status = RunStatusWire.ToWire(status) }, cancellationToken: ct));
        return runs.ToList();
    }

    public async Task<IReadOnlyList<RunCycle>> GetCyclesAsync(Guid runId, CancellationToken ct = default)
    {
        await using var conn = Connect();
        var rows = await conn.QueryAsync<RunCycle>(new CommandDefinition(CyclesSql, new { runId }, cancellationToken: ct));
        return rows.ToList();
    }

    public async Task<RunStep> AddStepAsync(RunStep step, CancellationToken ct = default)
    {
        step.Id = Guid.NewGuid();
        step.StartedAt = DateTime.UtcNow;
        await using var conn = Connect();
        await conn.ExecuteAsync("""
            INSERT INTO run_steps (id, run_id, node_name, status, started_at, commit_sha, metadata, cycle_number)
            VALUES (@Id, @RunId, @NodeName, @Status, @StartedAt, @CommitSha, @Metadata::jsonb, @CycleNumber)
            """, step);
        return step;
    }

    public async Task UpdateStepAsync(RunStep step, CancellationToken ct = default)
    {
        step.CompletedAt = DateTime.UtcNow;
        await using var conn = Connect();
        await conn.ExecuteAsync("""
            UPDATE run_steps
            SET status = @Status,
                completed_at = @CompletedAt,
                commit_sha = @CommitSha,
                metadata = COALESCE(@Metadata::jsonb, metadata),
                -- COALESCE for the reason metadata uses it: a later PATCH that carries
                -- no output must not blank one an earlier PATCH recorded.
                output = COALESCE(@Output, output)
            WHERE id = @Id
            """, step);
    }

    public async Task<Maybe<RunStep>> GetStepAsync(Guid stepId, CancellationToken ct = default)
    {
        await using var conn = Connect();
        var result = await conn.QuerySingleOrDefaultAsync<RunStep>(
            "SELECT * FROM run_steps WHERE id = @stepId", new { stepId });
        return result is not null ? Maybe<RunStep>.From(result) : Maybe<RunStep>.None;
    }

    public async Task<IReadOnlyList<RunStep>> ListStepsAsync(Guid runId, CancellationToken ct = default)
    {
        await using var conn = Connect();
        var steps = await conn.QueryAsync<RunStep>(
            "SELECT * FROM run_steps WHERE run_id = @runId ORDER BY started_at", new { runId });
        return steps.ToList();
    }

    public async Task<Maybe<Run>> FindByPrUrlAsync(string prUrl, CancellationToken ct = default)
    {
        await using var conn = Connect();
        var result = await conn.QuerySingleOrDefaultAsync<Run>(
            $"SELECT {RunColumns} FROM runs r WHERE r.pr_url = @prUrl ORDER BY r.started_at DESC LIMIT 1",
            new { prUrl });
        return result is not null ? Maybe<Run>.From(result) : Maybe<Run>.None;
    }

    public async Task<bool> SetPrUrlAsync(Guid runId, string? prUrl, CancellationToken ct = default)
    {
        await using var conn = Connect();
        return await conn.ExecuteAsync(new CommandDefinition(
            "UPDATE runs SET pr_url = @prUrl WHERE id = @runId", new { runId, prUrl }, cancellationToken: ct)) > 0;
    }

    public async Task<IReadOnlyList<Run>> ListChildrenAsync(Guid parentRunId, CancellationToken ct = default)
    {
        await using var conn = Connect();
        var results = await conn.QueryAsync<Run>(
            $"SELECT {RunColumns} FROM runs r WHERE r.parent_run_id = @pid ORDER BY r.started_at",
            new { pid = parentRunId });
        return results.ToList();
    }

    // One database call for the whole tree. Both statements walk the same recursive CTE over
    // parent_run_id; the path guards a cycle, which parent_run_id does not forbid.
    private const string RunSubtree = """
        WITH RECURSIVE tree AS (
            SELECT r.id, ARRAY[r.id] AS path FROM runs r WHERE r.id = @runId
            UNION ALL
            SELECT c.id, t.path || c.id FROM runs c JOIN tree t ON c.parent_run_id = t.id
            WHERE NOT c.id = ANY(t.path)
        )
        """;

    public async Task<RunTreeNode?> GetTreeAsync(Guid runId, CancellationToken ct = default)
    {
        await using var conn = Connect();
        using var read = await conn.QueryMultipleAsync(new CommandDefinition(
            RunSubtree + $"SELECT {RunColumns} FROM runs r JOIN tree USING (id);\n" +
            RunSubtree + "SELECT s.* FROM run_steps s JOIN tree ON s.run_id = tree.id ORDER BY s.started_at;",
            new { runId }, cancellationToken: ct));
        var treeRuns = (await read.ReadAsync<Run>()).ToList();
        var steps = (await read.ReadAsync<RunStep>()).ToLookup(step => step.RunId);
        foreach (var run in treeRuns)
            run.Steps = steps[run.Id].ToList();
        return treeRuns.FirstOrDefault(r => r.Id == runId) is { } root
            ? Assemble(root, treeRuns.ToLookup(r => r.ParentRunId), [root.Id])
            : null;
    }

    // Never descends into a run already on the way down: parent_run_id allows a cycle, and the
    // root's own parent_run_id (itself, or a run below it) would otherwise recurse until the
    // stack overflowed -- which no catch survives, and takes the process with it.
    private static RunTreeNode Assemble(Run node, ILookup<Guid?, Run> childrenOf, ImmutableHashSet<Guid> onPath) =>
        new(node, childrenOf[node.Id]
            .Where(child => !onPath.Contains(child.Id))
            .OrderBy(child => child.StartedAt)
            .Select(child => Assemble(child, childrenOf, onPath.Add(child.Id)))
            .ToList());
}
