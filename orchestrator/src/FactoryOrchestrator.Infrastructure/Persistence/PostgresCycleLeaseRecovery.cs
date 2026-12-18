using Dapper;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.Extensions.Logging;
using Npgsql;

namespace FactoryOrchestrator.Infrastructure.Persistence;

public sealed class PostgresCycleLeaseRecovery(
    NpgsqlDataSource dataSource, ILogger<PostgresCycleLeaseRecovery> logger) : ICycleLeaseRecovery
{
    private sealed record Expired(Guid RunId, int CycleNumber);

    public async Task<LeaseRecovery> RecoverExpiredAsync(CancellationToken ct = default)
    {
        await using var conn = await dataSource.OpenConnectionAsync(ct);
        var requeued = 0;
        List<Guid> failed = [];
        List<FiringStart> starts = [];
        foreach (var cycle in await ListExpiredAsync(conn, ct))
        {
            var outcome = await RecoverOneAsync(conn, cycle, ct);
            requeued += outcome.Requeued ? 1 : 0;
            if (outcome.Failed) failed.Add(cycle.RunId);
            starts.AddRange(outcome.Starts);
        }
        return new LeaseRecovery(requeued, failed, starts);
    }

    private sealed record Outcome(bool Requeued, bool Failed, IReadOnlyList<FiringStart> Starts);

    private static async Task<IReadOnlyList<Expired>> ListExpiredAsync(NpgsqlConnection conn, CancellationToken ct) =>
        (await conn.QueryAsync<Expired>(new CommandDefinition(
            """
            SELECT run_id AS RunId, cycle_number AS CycleNumber FROM run_cycles
             WHERE status = 'running' AND lease_expires_at < now() ORDER BY lease_expires_at
            """, cancellationToken: ct))).ToList();

    // One transaction per cycle, re-checked under SKIP LOCKED: a heartbeat that renewed the lease
    // since the listing, or another monitor already recovering it, is left alone.
    private async Task<Outcome> RecoverOneAsync(NpgsqlConnection conn, Expired cycle, CancellationToken ct)
    {
        await using var tx = await conn.BeginTransactionAsync(ct);
        var attempts = await conn.ExecuteScalarAsync<int?>(new CommandDefinition(
            """
            SELECT lease_attempts FROM run_cycles
             WHERE run_id = @RunId AND cycle_number = @CycleNumber AND status = 'running' AND lease_expires_at < now()
               FOR UPDATE SKIP LOCKED
            """, cycle, tx, cancellationToken: ct));
        if (attempts is null)
            return new Outcome(false, false, []);
        var outcome = attempts < CycleLeasePolicy.MaxRecoveries
            ? await RequeueAsync(conn, tx, cycle, ct)
            : await FailRunAsync(conn, tx, cycle, attempts.Value, ct);
        await tx.CommitAsync(ct);
        return outcome;
    }

    // current_node_id and state_json are left as the last checkpoint wrote them, which is the
    // whole point: the next worker resumes after the last finished node.
    private async Task<Outcome> RequeueAsync(NpgsqlConnection conn, NpgsqlTransaction tx, Expired cycle, CancellationToken ct)
    {
        await conn.ExecuteAsync(new CommandDefinition(
            """
            UPDATE run_cycles SET status = 'queued', lease_owner = NULL, lease_token = NULL, lease_expires_at = NULL,
                   lease_attempts = lease_attempts + 1
             WHERE run_id = @RunId AND cycle_number = @CycleNumber;
            UPDATE runs SET status = 'queued' WHERE id = @RunId AND status = 'running';
            """, cycle, tx, cancellationToken: ct));
        logger.LogWarning("Run {RunId} cycle {Cycle} lost its worker lease; requeued", cycle.RunId, cycle.CycleNumber);
        return new Outcome(true, false, []);
    }

    // The generic text alone hid a real cause (a rejected token) behind "lease expired".
    private static async Task<string> ExpiryDetailAsync(
        NpgsqlConnection conn, NpgsqlTransaction tx, Expired cycle, int attempts, CancellationToken ct)
    {
        var detail = $"worker lease expired {attempts + 1} times; the run is failed rather than retried again";
        var reported = await conn.ExecuteScalarAsync<string?>(new CommandDefinition(
            "SELECT rejected_failure FROM run_cycles WHERE run_id = @RunId AND cycle_number = @CycleNumber",
            cycle, tx, cancellationToken: ct));
        return string.IsNullOrWhiteSpace(reported) ? detail : $"{detail}; last failure reported by the worker: {reported}";
    }

    private async Task<Outcome> FailRunAsync(
        NpgsqlConnection conn, NpgsqlTransaction tx, Expired cycle, int attempts, CancellationToken ct)
    {
        var detail = await ExpiryDetailAsync(conn, tx, cycle, attempts, ct);
        await conn.ExecuteAsync(new CommandDefinition(
            """
            UPDATE run_cycles SET status = 'failed', termination_reason = @reason, error = @detail, completed_at = now(),
                   lease_owner = NULL, lease_token = NULL, lease_expires_at = NULL
             WHERE run_id = @RunId AND cycle_number = @CycleNumber
            """, new { cycle.RunId, cycle.CycleNumber, reason = CycleLeasePolicy.ExpiredTerminationReason, detail }, tx, cancellationToken: ct));
        var starts = await RunTerminalTransition.EndAsync(conn, tx, new RunEnd(
            cycle.RunId, RunStatus.Failed, detail, CycleLeasePolicy.ExpiredTerminationReason, CyclesCompleted: cycle.CycleNumber), ct);
        logger.LogError("Run {RunId} cycle {Cycle} failed: {Detail}", cycle.RunId, cycle.CycleNumber, detail);
        return new Outcome(false, true, starts);
    }
}
