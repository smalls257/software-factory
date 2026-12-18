using System.Text.Json;
using CSharpFunctionalExtensions;
using Dapper;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure.Composition;
using Microsoft.Extensions.Logging;
using Npgsql;

namespace FactoryOrchestrator.Infrastructure.Persistence;

public sealed partial class PostgresCycleLeaseRepository
{
    public async Task<Result<CycleCompletion, LeaseFailure>> CompleteAsync(
        CycleCompleteRequest request, string pinClosureJson, CancellationToken ct = default)
    {
        var closure = JsonSerializer.Deserialize<PinClosure>(pinClosureJson)
            ?? throw new JsonException("pin closure deserialized to null");
        await using var conn = await dataSource.OpenConnectionAsync(ct);
        await using var tx = await conn.BeginTransactionAsync(ct);
        var carryJson = await LockRunningCycleAsync(conn, tx, request.Lease, ct);
        if (carryJson is null)
            return await RejectCompletionAsync(conn, tx, request, ct);
        var history = await LoadConvergenceHistoryAsync(conn, tx, request.Lease, ct);
        var plan = CycleCompletionPlanner.Plan(closure, request.Lease.CycleNumber, request, carryJson, history);
        var completion = await ApplyPlanAsync(conn, tx, request, plan, ct);
        await tx.CommitAsync(ct);
        WarnIfKeptSandboxWasDropped(request, completion);
        logger.LogInformation("Run {RunId} cycle {Cycle} completed as {Completion}", request.Lease.RunId, request.Lease.CycleNumber, completion);
        return completion;
    }

    private static async Task<Result<CycleCompletion, LeaseFailure>> RejectCompletionAsync(
        NpgsqlConnection conn, NpgsqlTransaction tx, CycleCompleteRequest request, CancellationToken ct)
    {
        var failure = await WhyNoLeaseAsync(conn, tx, request.Lease, ct);
        if (failure.Kind == LeaseFailureKind.LeaseLost)
            await RememberRejectedFailureAsync(conn, tx, request, ct);
        await tx.CommitAsync(ct);
        return Result.Failure<CycleCompletion, LeaseFailure>(failure);
    }

    // Diagnostic only: no state changes, so a stale worker cannot steer the cycle, yet the cause of
    // its failure is not lost behind the generic "lease expired" text.
    private static Task RememberRejectedFailureAsync(
        NpgsqlConnection conn, NpgsqlTransaction tx, CycleCompleteRequest r, CancellationToken ct) =>
        r.Outcome != CycleOutcome.Failed || string.IsNullOrWhiteSpace(r.Error)
            ? Task.CompletedTask
            : conn.ExecuteAsync(new CommandDefinition(
                """
                UPDATE run_cycles SET rejected_failure = left(@Error, 2000)
                 WHERE run_id = @RunId AND cycle_number = @CycleNumber AND status IN ('queued', 'running')
                """, new { r.Error, r.Lease.RunId, r.Lease.CycleNumber }, tx, cancellationToken: ct));

    private static Task<string?> LockRunningCycleAsync(
        NpgsqlConnection conn, NpgsqlTransaction tx, CycleLeaseKey lease, CancellationToken ct) =>
        conn.ExecuteScalarAsync<string?>(new CommandDefinition(
            """
            SELECT carry_json::text FROM run_cycles
             WHERE run_id = @RunId AND cycle_number = @CycleNumber AND lease_token = @LeaseToken AND status = 'running'
               FOR UPDATE
            """, lease, tx, cancellationToken: ct));

    private static async Task<IReadOnlyList<double>> LoadConvergenceHistoryAsync(
        NpgsqlConnection conn, NpgsqlTransaction tx, CycleLeaseKey lease, CancellationToken ct) =>
        (await conn.QueryAsync<double>(new CommandDefinition(
            """
            SELECT convergence_value FROM run_cycles
             WHERE run_id = @RunId AND cycle_number < @CycleNumber AND convergence_value IS NOT NULL
             ORDER BY cycle_number
            """, lease, tx, cancellationToken: ct))).ToList();

    private static async Task<CycleCompletion> ApplyPlanAsync(
        NpgsqlConnection conn, NpgsqlTransaction tx, CycleCompleteRequest request, CyclePlan plan, CancellationToken ct)
    {
        await CloseCycleAsync(conn, tx, request, plan.Record, ct);
        return plan switch
        {
            CyclePlan.Continue next => await ContinueLoopAsync(conn, tx, request, next, ct),
            CyclePlan.Stop stop => await StopLoopAsync(conn, tx, request, stop, ct),
            _ => throw new InvalidOperationException($"unknown cycle plan {plan.GetType().Name}"),
        };
    }

    private static Task CloseCycleAsync(
        NpgsqlConnection conn, NpgsqlTransaction tx, CycleCompleteRequest r, CycleRecord record, CancellationToken ct) =>
        conn.ExecuteAsync(new CommandDefinition(
            """
            UPDATE run_cycles
               SET status = @Status, termination_reason = @TerminationReason, error = @Error, terminal_node = @TerminalNode,
                   convergence_metric = @ConvergenceMetric, convergence_value = @ConvergenceValue, dropped_events = @DroppedEvents,
                   completed_at = now(), lease_owner = NULL, lease_token = NULL, lease_expires_at = NULL
             WHERE run_id = @RunId AND cycle_number = @CycleNumber
            """,
            new
            {
                record.Status, record.TerminationReason, record.Error, record.ConvergenceMetric, record.ConvergenceValue,
                r.TerminalNode, r.DroppedEvents, r.Lease.RunId, r.Lease.CycleNumber,
            }, tx, cancellationToken: ct));

    // The next cycle is inserted in the same transaction that closes this one, so a crash
    // between them cannot leave a run that is neither continuing nor over.
    private static async Task<CycleCompletion> ContinueLoopAsync(
        NpgsqlConnection conn, NpgsqlTransaction tx, CycleCompleteRequest r, CyclePlan.Continue next, CancellationToken ct)
    {
        await conn.ExecuteAsync(new CommandDefinition(
            """
            INSERT INTO run_cycles (run_id, cycle_number, status, started_at, carry_json, state_json, node_sequence)
            VALUES (@RunId, @NextCycle, 'queued', now(), @CarryJson::jsonb, '{}'::jsonb, '[]'::jsonb)
            """, new { r.Lease.RunId, next.NextCycle, next.CarryJson }, tx, cancellationToken: ct));
        await conn.ExecuteAsync(new CommandDefinition(
            """
            UPDATE runs SET status = 'queued', cycles_completed = @NextCycle, pr_url = COALESCE(@PrUrl, pr_url)
             WHERE id = @RunId AND status NOT IN ('completed', 'failed', 'cancelled')
            """, new { r.Lease.RunId, next.NextCycle, r.PrUrl }, tx, cancellationToken: ct));
        return new CycleCompletion.ContinuedAsNew(next.NextCycle);
    }

    private static async Task<CycleCompletion> StopLoopAsync(
        NpgsqlConnection conn, NpgsqlTransaction tx, CycleCompleteRequest r, CyclePlan.Stop stop, CancellationToken ct)
    {
        var dropped = await conn.ExecuteScalarAsync<int>(new CommandDefinition(
            "SELECT COALESCE(SUM(dropped_events), 0)::int FROM run_cycles WHERE run_id = @RunId", new { r.Lease.RunId }, tx, cancellationToken: ct));
        var kept = KeptSandbox.ForRunEnd(stop.FinalStatus, r.KeptSandbox);
        var ended = await RunTerminalTransition.TryEndAsync(conn, tx, new RunEnd(
            r.Lease.RunId, stop.FinalStatus, stop.RunError, stop.TerminationReason,
            CyclesCompleted: r.Lease.CycleNumber + 1, AgentOutput: r.AgentOutput, DroppedEvents: dropped,
            PrUrl: r.PrUrl, FailureReasonJson: r.FailureReasonJson, KeptSandbox: kept), ct);
        return new CycleCompletion.LoopStopped(
            stop.FinalStatus, stop.TerminationReason, ended.Starts, KeptSandboxRecorded: Recorded(r.KeptSandbox, kept, ended));
    }

    // Null when the worker kept nothing; false tells it the record was not stored, so the sandbox
    // it marked kept has no release path and the worker must delete it instead of leaking it.
    private static bool? Recorded(KeptSandbox? reported, KeptSandbox? stored, RunEnded ended) =>
        reported is null ? null : stored is not null && ended.Closed;

    private void WarnIfKeptSandboxWasDropped(CycleCompleteRequest request, CycleCompletion completion)
    {
        if (request.KeptSandbox is { } kept && completion is CycleCompletion.LoopStopped { KeptSandboxRecorded: false } stopped)
            logger.LogWarning(
                "Run {RunId} reported kept sandbox {Sandbox} but it was not recorded (final status {FinalStatus}); no release path exists for it",
                request.Lease.RunId, kept.Name, stopped.FinalStatus);
    }
}
