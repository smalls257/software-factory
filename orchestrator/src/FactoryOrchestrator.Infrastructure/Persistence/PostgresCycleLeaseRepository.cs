using System.Text.Json;
using CSharpFunctionalExtensions;
using Dapper;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure.Composition;
using Microsoft.Extensions.Logging;
using Npgsql;

namespace FactoryOrchestrator.Infrastructure.Persistence;

/// <summary>
/// The worker-facing half of the cycle-lease walker. Lock order is always the cycle row first,
/// then the run row (and never the reverse), so a cancel and a completion cannot deadlock.
/// </summary>
public sealed partial class PostgresCycleLeaseRepository(
    NpgsqlDataSource dataSource, ILogger<PostgresCycleLeaseRepository> logger) : ICycleLeaseRepository
{
    private static readonly double LeaseSeconds = CycleLeasePolicy.LeaseDuration.TotalSeconds;

    public async Task<Maybe<CycleClaim>> ClaimNextAsync(string workerId, CancellationToken ct = default)
    {
        logger.LogDebug("Worker {WorkerId} claiming the next queued cycle", workerId);
        await using var conn = await dataSource.OpenConnectionAsync(ct);
        await using var tx = await conn.BeginTransactionAsync(ct);
        var leased = await LeaseOldestQueuedAsync(conn, tx, workerId, ct);
        if (leased is null)
            return Maybe<CycleClaim>.None;
        var claim = await DescribeClaimAsync(conn, tx, leased, ct);
        await tx.CommitAsync(ct);
        logger.LogInformation("Worker {WorkerId} claimed run {RunId} cycle {Cycle}", workerId, claim.RunId, claim.CycleNumber);
        return claim;
    }

    public async Task ReleaseClaimAsync(CycleLeaseKey lease, CancellationToken ct = default)
    {
        await using var conn = await dataSource.OpenConnectionAsync(ct);
        await using var tx = await conn.BeginTransactionAsync(ct);
        var requeued = await conn.ExecuteAsync(new CommandDefinition(
            """
            UPDATE run_cycles SET status = 'queued', lease_owner = NULL, lease_token = NULL, lease_expires_at = NULL
             WHERE run_id = @RunId AND cycle_number = @CycleNumber AND lease_token = @LeaseToken AND status = 'running'
            """, lease, tx, cancellationToken: ct));
        if (requeued > 0)
            await SetRunStatusAsync(conn, tx, lease.RunId, RunStatus.Queued, ct);
        await tx.CommitAsync(ct);
    }

    public async Task<Result<HeartbeatResult, LeaseFailure>> HeartbeatAsync(CycleLeaseKey lease, CancellationToken ct = default)
    {
        await using var conn = await dataSource.OpenConnectionAsync(ct);
        var expires = await conn.ExecuteScalarAsync<DateTime?>(new CommandDefinition(
            """
            UPDATE run_cycles
               SET lease_expires_at = CASE WHEN status = 'running' THEN now() + make_interval(secs => @leaseSeconds) ELSE lease_expires_at END
             WHERE run_id = @RunId AND cycle_number = @CycleNumber AND lease_token = @LeaseToken AND status IN ('running', 'cancelled')
            RETURNING lease_expires_at
            """, new { lease.RunId, lease.CycleNumber, lease.LeaseToken, leaseSeconds = LeaseSeconds }, cancellationToken: ct));
        if (expires is null)
            return Result.Failure<HeartbeatResult, LeaseFailure>(await WhyNoLeaseAsync(conn, null, lease, ct));
        return new HeartbeatResult(await IsCancelledAsync(conn, null, lease.RunId, ct), expires.Value);
    }

    public async Task<Result<HeartbeatResult, LeaseFailure>> CheckpointAsync(NodeCheckpointRequest request, CancellationToken ct = default)
    {
        await using var conn = await dataSource.OpenConnectionAsync(ct);
        await using var tx = await conn.BeginTransactionAsync(ct);
        var expires = await AdvanceCursorAsync(conn, tx, request, ct);
        if (expires is null)
            return Result.Failure<HeartbeatResult, LeaseFailure>(await WhyNoLeaseAsync(conn, tx, request.Lease, ct));
        await InsertStepAsync(conn, tx, request, ct);
        await SetPrUrlAsync(conn, tx, request.Lease.RunId, request.PrUrl, ct);
        await tx.CommitAsync(ct);
        return new HeartbeatResult(false, expires.Value);
    }

    public async Task<UnitResult<LeaseFailure>> SuspendAtGateAsync(SuspendGateRequest request, CancellationToken ct = default)
    {
        await using var conn = await dataSource.OpenConnectionAsync(ct);
        await using var tx = await conn.BeginTransactionAsync(ct);
        if (!await ParkCycleAtGateAsync(conn, tx, request, ct))
            return UnitResult.Failure(await WhyNoLeaseAsync(conn, tx, request.Lease, ct));
        await SetRunStatusAsync(conn, tx, request.Lease.RunId, RunStatus.WaitingGate, ct);
        await SetPrUrlAsync(conn, tx, request.Lease.RunId, request.PrUrl, ct);
        await RaiseGateAttentionAsync(conn, tx, request, ct);
        await tx.CommitAsync(ct);
        logger.LogInformation("Run {RunId} cycle {Cycle} suspended at gate {Gate}", request.Lease.RunId, request.Lease.CycleNumber, request.GateNodeId);
        return UnitResult.Success<LeaseFailure>();
    }

    private static async Task<DateTime?> AdvanceCursorAsync(
        NpgsqlConnection conn, NpgsqlTransaction tx, NodeCheckpointRequest r, CancellationToken ct) =>
        await conn.ExecuteScalarAsync<DateTime?>(new CommandDefinition(
            """
            UPDATE run_cycles
               SET current_node_id = COALESCE(@NextNodeId, current_node_id), state_json = @StateJson::jsonb,
                   node_sequence = node_sequence || to_jsonb(@NodeId::text),
                   lease_expires_at = now() + make_interval(secs => @leaseSeconds)
             WHERE run_id = @RunId AND cycle_number = @CycleNumber AND lease_token = @LeaseToken AND status = 'running'
            RETURNING lease_expires_at
            """,
            new { r.NextNodeId, r.StateJson, r.NodeId, r.Lease.RunId, r.Lease.CycleNumber, r.Lease.LeaseToken, leaseSeconds = LeaseSeconds },
            tx, cancellationToken: ct));

    private static Task InsertStepAsync(NpgsqlConnection conn, NpgsqlTransaction tx, NodeCheckpointRequest r, CancellationToken ct) =>
        conn.ExecuteAsync(new CommandDefinition(
            """
            INSERT INTO run_steps (id, run_id, node_name, status, started_at, completed_at, output, commit_sha, metadata, cycle_number)
            VALUES (gen_random_uuid(), @RunId, @NodeId, @NodeStatus, @StartedAt, @CompletedAt, @Output, @CommitSha, @MetadataJson::jsonb, @CycleNumber)
            """,
            new { r.Lease.RunId, r.Lease.CycleNumber, r.NodeId, r.NodeStatus, r.StartedAt, r.CompletedAt, r.Output, r.CommitSha, r.MetadataJson },
            tx, cancellationToken: ct));

    private static async Task<bool> ParkCycleAtGateAsync(
        NpgsqlConnection conn, NpgsqlTransaction tx, SuspendGateRequest r, CancellationToken ct) =>
        await conn.ExecuteAsync(new CommandDefinition(
            """
            UPDATE run_cycles
               SET status = 'waiting_gate', current_node_id = @GateNodeId, state_json = @StateJson::jsonb,
                   node_sequence = node_sequence || to_jsonb(@GateNodeId::text),
                   lease_owner = NULL, lease_token = NULL, lease_expires_at = NULL
             WHERE run_id = @RunId AND cycle_number = @CycleNumber AND lease_token = @LeaseToken AND status = 'running'
            """,
            new { r.GateNodeId, r.StateJson, r.Lease.RunId, r.Lease.CycleNumber, r.Lease.LeaseToken }, tx, cancellationToken: ct)) > 0;

    private static Task RaiseGateAttentionAsync(NpgsqlConnection conn, NpgsqlTransaction tx, SuspendGateRequest r, CancellationToken ct) =>
        conn.ExecuteAsync(new CommandDefinition(
            """
            INSERT INTO attention_items (run_id, task_id, node, event_type, message, metadata)
            SELECT id, task_id, @GateNodeId, 'gate_waiting', COALESCE(@Message, 'Run is waiting for a human decision at gate ' || @GateNodeId),
                   jsonb_build_object('pr_url', pr_url, 'cycle', @CycleNumber)
              FROM runs WHERE id = @RunId
            """, new { r.GateNodeId, r.Message, r.Lease.RunId, r.Lease.CycleNumber }, tx, cancellationToken: ct));

    // Not a gate: a cancelled run's lease is simply over, and a stale token says the cycle moved on.
    private static async Task<LeaseFailure> WhyNoLeaseAsync(
        NpgsqlConnection conn, NpgsqlTransaction? tx, CycleLeaseKey lease, CancellationToken ct)
    {
        var runStatus = await conn.ExecuteScalarAsync<string?>(new CommandDefinition(
            """
            SELECT r.status FROM run_cycles c JOIN runs r ON r.id = c.run_id
             WHERE c.run_id = @RunId AND c.cycle_number = @CycleNumber
            """, new { lease.RunId, lease.CycleNumber }, tx, cancellationToken: ct));
        if (runStatus is null)
            return new LeaseFailure(LeaseFailureKind.CycleNotFound, $"run {lease.RunId} has no cycle {lease.CycleNumber}");
        if (RunStatusWire.Parse(runStatus) is { IsSuccess: true, Value: var status } && RunStatusWire.IsTerminal(status))
            return new LeaseFailure(LeaseFailureKind.RunEnded, $"run {lease.RunId} is {runStatus}");
        return new LeaseFailure(LeaseFailureKind.LeaseLost, $"lease on run {lease.RunId} cycle {lease.CycleNumber} is no longer held by this token");
    }

    private static async Task<bool> IsCancelledAsync(NpgsqlConnection conn, NpgsqlTransaction? tx, Guid runId, CancellationToken ct) =>
        await conn.ExecuteScalarAsync<bool>(new CommandDefinition(
            "SELECT status = 'cancelled' FROM runs WHERE id = @runId", new { runId }, tx, cancellationToken: ct));

    private static Task SetRunStatusAsync(NpgsqlConnection conn, NpgsqlTransaction tx, Guid runId, RunStatus status, CancellationToken ct) =>
        conn.ExecuteAsync(new CommandDefinition(
            "UPDATE runs SET status = @status WHERE id = @runId AND status NOT IN ('completed', 'failed', 'cancelled')",
            new { runId, status = RunStatusWire.ToWire(status) }, tx, cancellationToken: ct));

    private static Task SetPrUrlAsync(NpgsqlConnection conn, NpgsqlTransaction tx, Guid runId, string? prUrl, CancellationToken ct) =>
        prUrl is null
            ? Task.CompletedTask
            : conn.ExecuteAsync(new CommandDefinition("UPDATE runs SET pr_url = @prUrl WHERE id = @runId", new { runId, prUrl }, tx, cancellationToken: ct));
}
