using Dapper;
using FactoryOrchestrator.Core.Models;
using Npgsql;

namespace FactoryOrchestrator.Tests.Integration.Fakes;

/// <summary>
/// Direct SQL test seeders for runs and run_cycles used by read-path and queue integration tests
/// now that IRunRepository exposes reads and step mutations only.
/// </summary>
internal static class TestRunSeed
{
    public static async Task<Guid> InsertRunAsync(
        NpgsqlDataSource dataSource,
        Guid taskId,
        Guid? claimId = null,
        Guid? parentRunId = null,
        DateTime? startedAt = null,
        DateTime? completedAt = null,
        string? error = null,
        Guid? pinId = null,
        string? pinContentHash = null)
    {
        var runId = Guid.NewGuid();
        var status = completedAt is not null ? (error is not null ? "failed" : "completed") : "running";
        await using var conn = await dataSource.OpenConnectionAsync();
        await conn.ExecuteAsync(
            """
            INSERT INTO runs (id, task_id, status, attempt, started_at, completed_at, error, claim_id, parent_run_id, pin_id, pin_content_hash)
            VALUES (@runId, @taskId, @status, 1, @startedAt, @completedAt, @error, @claimId, @parentRunId, @pinId, @pinContentHash)
            """,
            new
            {
                runId,
                taskId,
                status,
                startedAt = startedAt ?? DateTime.UtcNow,
                completedAt,
                error,
                claimId,
                parentRunId,
                pinId,
                pinContentHash,
            });
        return runId;
    }

    public static async Task<Guid> InsertRunAsync(
        string connectionString,
        Guid taskId,
        Guid? pinId = null,
        string? pinContentHash = null)
    {
        await using var ds = NpgsqlDataSource.Create(connectionString);
        return await InsertRunAsync(ds, taskId, pinId: pinId, pinContentHash: pinContentHash);
    }

    public static async Task UpsertCycleAsync(NpgsqlDataSource dataSource, RunCycle cycle)
    {
        await using var conn = await dataSource.OpenConnectionAsync();
        await conn.ExecuteAsync(
            """
            INSERT INTO run_cycles
                (run_id, cycle_number, status, termination_reason, error, terminal_node,
                 convergence_metric, convergence_value, dropped_events, started_at, completed_at,
                 current_node_id, state_json, node_sequence)
            VALUES
                (@RunId, @CycleNumber, @Status, @TerminationReason, @Error, @TerminalNode,
                 @ConvergenceMetric, @ConvergenceValue, @DroppedEvents, @StartedAt, @CompletedAt,
                 @CurrentNodeId, COALESCE(@StateJson, '{}')::jsonb, COALESCE(@NodeSequence, '[]')::jsonb)
            ON CONFLICT (run_id, cycle_number) DO UPDATE SET
                status = EXCLUDED.status,
                termination_reason = EXCLUDED.termination_reason,
                error = EXCLUDED.error,
                terminal_node = EXCLUDED.terminal_node,
                convergence_metric = EXCLUDED.convergence_metric,
                convergence_value = EXCLUDED.convergence_value,
                dropped_events = EXCLUDED.dropped_events,
                completed_at = EXCLUDED.completed_at
            """,
            cycle);
    }

    public static Task CloseRunAsync(NpgsqlDataSource dataSource, Guid runId, string? error) =>
        CloseRunInternalAsync(dataSource, runId, error);

    private static async Task CloseRunInternalAsync(NpgsqlDataSource dataSource, Guid runId, string? error)
    {
        await using var conn = await dataSource.OpenConnectionAsync();
        await conn.ExecuteAsync(
            """
            UPDATE runs
               SET status = CASE WHEN @error IS NULL THEN 'completed' ELSE 'failed' END,
                   completed_at = COALESCE(completed_at, now()),
                   error = COALESCE(error, @error)
             WHERE id = @runId
            """,
            new { runId, error });
    }
}
