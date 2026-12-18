using System.Text.Json;
using CSharpFunctionalExtensions;
using Dapper;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.Extensions.Logging;
using Npgsql;

namespace FactoryOrchestrator.Infrastructure.Persistence;

public sealed class PostgresRunControl(NpgsqlDataSource dataSource, ILogger<PostgresRunControl> logger) : IRunControl
{
    public async Task StartQueuedRunAsync(NewQueuedRun run, CancellationToken ct = default)
    {
        await using var conn = await dataSource.OpenConnectionAsync(ct);
        await using var tx = await conn.BeginTransactionAsync(ct);
        var inserted = await InsertRunAsync(conn, tx, run, ct);
        await InsertFirstCycleAsync(conn, tx, run, ct);
        await tx.CommitAsync(ct);
        logger.LogInformation("Run {RunId} queued for task {TaskId} (new row: {Inserted})", run.RunId, run.TaskId, inserted);
    }

    public async Task<UnitResult<RunControlFailure>> ResumeGateAsync(Guid runId, GateVerdict verdict, CancellationToken ct = default)
    {
        await using var conn = await dataSource.OpenConnectionAsync(ct);
        await using var tx = await conn.BeginTransactionAsync(ct);
        if (!await QueueWaitingCycleAsync(conn, tx, runId, verdict, ct))
            return UnitResult.Failure(await WhyNotWaitingAsync(conn, tx, runId, ct));
        await conn.ExecuteAsync(new CommandDefinition(
            "UPDATE runs SET status = 'queued' WHERE id = @runId AND status = 'waiting_gate'", new { runId }, tx, cancellationToken: ct));
        await ResolveGateAttentionAsync(conn, tx, runId, verdict.DecidedBy, ct);
        await tx.CommitAsync(ct);
        logger.LogInformation("Run {RunId} gate {Verdict} by {DecidedBy}; queued to resume", runId, verdict.Approved ? "approved" : "rejected", verdict.DecidedBy);
        return UnitResult.Success<RunControlFailure>();
    }

    public async Task<Result<RunCancellation, RunControlFailure>> CancelAsync(Guid runId, string reason, CancellationToken ct = default)
    {
        await using var conn = await dataSource.OpenConnectionAsync(ct);
        var open = await FindOpenRunAsync(conn, runId, ct);
        if (open.IsFailure)
            return Result.Failure<RunCancellation, RunControlFailure>(open.Error);
        await using var tx = await conn.BeginTransactionAsync(ct);
        await CancelOpenCyclesAsync(conn, tx, runId, reason, ct);
        var starts = await RunTerminalTransition.EndAsync(conn, tx, new RunEnd(runId, RunStatus.Cancelled, reason, "cancelled"), ct);
        await tx.CommitAsync(ct);
        logger.LogInformation("Run {RunId} cancelled: {Reason}", runId, reason);
        return new RunCancellation(open.Value, starts);
    }

    private static async Task<bool> InsertRunAsync(NpgsqlConnection conn, NpgsqlTransaction tx, NewQueuedRun r, CancellationToken ct) =>
        await conn.ExecuteAsync(new CommandDefinition(
            """
            INSERT INTO runs (id, task_id, status, attempt, started_at, claim_id, pin_id, pin_content_hash,
                              rewound_from_run_id, rewind_to_sha, start_node, parent_run_id)
            VALUES (@RunId, @TaskId, 'queued', 1 + (SELECT COUNT(*) FROM runs WHERE task_id = @TaskId), now(), @ClaimId, @PinId,
                    @PinContentHash, @RewoundFromRunId, @RewindToSha, @StartNode, @ParentRunId)
            ON CONFLICT (id) DO NOTHING
            """, r, tx, cancellationToken: ct)) > 0;

    private static Task InsertFirstCycleAsync(NpgsqlConnection conn, NpgsqlTransaction tx, NewQueuedRun r, CancellationToken ct) =>
        conn.ExecuteAsync(new CommandDefinition(
            """
            INSERT INTO run_cycles (run_id, cycle_number, status, started_at, current_node_id, state_json, carry_json, node_sequence)
            VALUES (@RunId, 0, 'queued', now(), @StartNode, '{}'::jsonb, '{}'::jsonb, '[]'::jsonb)
            ON CONFLICT (run_id, cycle_number) DO NOTHING
            """, r, tx, cancellationToken: ct));

    private static async Task<bool> QueueWaitingCycleAsync(
        NpgsqlConnection conn, NpgsqlTransaction tx, Guid runId, GateVerdict verdict, CancellationToken ct) =>
        await conn.ExecuteAsync(new CommandDefinition(
            """
            UPDATE run_cycles
               SET status = 'queued', state_json = jsonb_set(COALESCE(state_json, '{}'::jsonb), '{gate_decision}', @decision::jsonb)
             WHERE run_id = @runId AND status = 'waiting_gate'
            """, new { runId, decision = DecisionJson(verdict) }, tx, cancellationToken: ct)) > 0;

    private static string DecisionJson(GateVerdict v) => JsonSerializer.Serialize(new Dictionary<string, object?>
    {
        ["approved"] = v.Approved, ["reason"] = v.Reason, ["decided_by"] = v.DecidedBy, ["decided_at"] = DateTime.UtcNow,
    });

    private static async Task<RunControlFailure> WhyNotWaitingAsync(
        NpgsqlConnection conn, NpgsqlTransaction tx, Guid runId, CancellationToken ct)
    {
        var status = await conn.ExecuteScalarAsync<string?>(new CommandDefinition(
            "SELECT status FROM runs WHERE id = @runId", new { runId }, tx, cancellationToken: ct));
        if (status is null)
            return new RunControlFailure(RunControlFailureKind.RunNotFound, $"run {runId} not found");
        var ended = RunStatusWire.Parse(status) is { IsSuccess: true, Value: var s } && RunStatusWire.IsTerminal(s);
        return new RunControlFailure(
            ended ? RunControlFailureKind.AlreadyEnded : RunControlFailureKind.NotWaitingForGate, $"run {runId} is {status}, not waiting at a gate");
    }

    private static Task ResolveGateAttentionAsync(NpgsqlConnection conn, NpgsqlTransaction tx, Guid runId, string by, CancellationToken ct) =>
        conn.ExecuteAsync(new CommandDefinition(
            """
            UPDATE attention_items SET resolved = TRUE, resolved_at = now(), resolved_by = @by
             WHERE run_id = @runId AND event_type = 'gate_waiting' AND NOT resolved
            """, new { runId, by }, tx, cancellationToken: ct));

    private static async Task<Result<Guid, RunControlFailure>> FindOpenRunAsync(NpgsqlConnection conn, Guid runId, CancellationToken ct)
    {
        var row = await conn.QuerySingleOrDefaultAsync<(Guid TaskId, string Status)?>(new CommandDefinition(
            "SELECT task_id AS TaskId, status AS Status FROM runs WHERE id = @runId", new { runId }, cancellationToken: ct));
        if (row is not { } found)
            return Result.Failure<Guid, RunControlFailure>(new(RunControlFailureKind.RunNotFound, $"run {runId} not found"));
        var parsed = RunStatusWire.Parse(found.Status);
        if (parsed.IsSuccess && RunStatusWire.IsTerminal(parsed.Value))
            return Result.Failure<Guid, RunControlFailure>(new(RunControlFailureKind.AlreadyEnded, $"run {runId} already {found.Status}"));
        return Result.Success<Guid, RunControlFailure>(found.TaskId);
    }

    // The lease token is kept so the worker's next heartbeat still matches its cycle and answers
    // cancel_requested; every other open cycle simply stops being claimable.
    private static Task CancelOpenCyclesAsync(NpgsqlConnection conn, NpgsqlTransaction tx, Guid runId, string reason, CancellationToken ct) =>
        conn.ExecuteAsync(new CommandDefinition(
            """
            UPDATE run_cycles SET status = 'cancelled', termination_reason = 'cancelled', error = @reason, completed_at = now()
             WHERE run_id = @runId AND status IN ('queued', 'running', 'waiting_gate')
            """, new { runId, reason }, tx, cancellationToken: ct));
}
