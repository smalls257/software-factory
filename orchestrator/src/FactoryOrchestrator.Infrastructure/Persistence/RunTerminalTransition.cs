using Dapper;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Models;
using Npgsql;

namespace FactoryOrchestrator.Infrastructure.Persistence;

/// <summary>How a run ended, as the one terminal write needs it.</summary>
internal sealed record RunEnd(
    Guid RunId,
    RunStatus Status,
    string? Error,
    string? TerminationReason,
    int? CyclesCompleted = null,
    string? AgentOutput = null,
    int? DroppedEvents = null,
    string? PrUrl = null,
    string? FailureReasonJson = null,
    KeptSandbox? KeptSandbox = null);

/// <summary>Closed is false when the run had already ended, so nothing in the RunEnd was written.</summary>
internal sealed record RunEnded(bool Closed, IReadOnlyList<FiringStart> Starts);

/// <summary>
/// The single terminal transition of a run -- completion, a failed cycle, a cancel and an
/// expired lease all end here -- so the run row, its task, the tasks waiting behind it and the
/// Trigger slot it held can never disagree about whether it is over (Shield).
/// </summary>
internal static class RunTerminalTransition
{
    private sealed record ClosedRun(Guid TaskId, Guid? ClaimId);

    /// <summary>
    /// Idempotent: a run that already ended is left as it ended and nothing else is touched.
    /// Returns the Trigger firings the ending freed a slot for; the caller starts them after commit.
    /// </summary>
    public static async Task<IReadOnlyList<FiringStart>> EndAsync(
        NpgsqlConnection conn, NpgsqlTransaction tx, RunEnd end, CancellationToken ct) =>
        (await TryEndAsync(conn, tx, end, ct)).Starts;

    /// <summary>
    /// Like <see cref="EndAsync"/>, but says whether this call ended the run, so a caller that handed
    /// the run something to record (a kept sandbox) knows whether it was recorded.
    /// </summary>
    public static async Task<RunEnded> TryEndAsync(
        NpgsqlConnection conn, NpgsqlTransaction tx, RunEnd end, CancellationToken ct)
    {
        var closed = await CloseRunAsync(conn, tx, end, ct);
        if (closed is null)
            return new RunEnded(false, []);
        await ResolveGateAttentionAsync(conn, tx, end.RunId, ct);
        await TaskQueue.ReleaseRunTaskInTxAsync(conn, tx, closed.TaskId, closed.ClaimId, TaskStatusOf(end.Status), ct);
        return new RunEnded(true, await FreeTriggerSlotAsync(conn, tx, closed.TaskId, ct));
    }

    private static Task<ClosedRun?> CloseRunAsync(NpgsqlConnection conn, NpgsqlTransaction tx, RunEnd end, CancellationToken ct) =>
        conn.QuerySingleOrDefaultAsync<ClosedRun>(new CommandDefinition(
            """
            UPDATE runs SET status = @status, completed_at = now(), error = @Error, termination_reason = @TerminationReason,
                   cycles_completed = COALESCE(@CyclesCompleted, cycles_completed),
                   agent_output = COALESCE(@AgentOutput, agent_output),
                   dropped_events = COALESCE(@DroppedEvents, dropped_events),
                   pr_url = COALESCE(@PrUrl, pr_url),
                   failure_reason = COALESCE(@FailureReasonJson::jsonb, failure_reason),
                   kept_sandbox_name = @KeptSandboxName, kept_sandbox_expires_at = @KeptSandboxExpiresAt
             WHERE id = @RunId AND status NOT IN ('completed', 'failed', 'cancelled')
            RETURNING task_id AS TaskId, claim_id AS ClaimId
            """,
            new
            {
                end.RunId, status = RunStatusWire.ToWire(end.Status), end.Error, end.TerminationReason,
                end.CyclesCompleted, end.AgentOutput, end.DroppedEvents, end.PrUrl, end.FailureReasonJson,
                KeptSandboxName = end.KeptSandbox?.Name,
                KeptSandboxExpiresAt = end.KeptSandbox?.ExpiresAt.ToUniversalTime(),
            }, tx, cancellationToken: ct));

    private static Task ResolveGateAttentionAsync(NpgsqlConnection conn, NpgsqlTransaction tx, Guid runId, CancellationToken ct) =>
        conn.ExecuteAsync(new CommandDefinition(
            """
            UPDATE attention_items SET resolved = TRUE, resolved_at = now(), resolved_by = 'system'
             WHERE run_id = @runId AND event_type = 'gate_waiting' AND NOT resolved
            """, new { runId }, tx, cancellationToken: ct));

    private static FactoryTaskStatus TaskStatusOf(RunStatus final) => final switch
    {
        RunStatus.Completed => FactoryTaskStatus.Completed,
        RunStatus.Failed => FactoryTaskStatus.Failed,
        RunStatus.Cancelled => FactoryTaskStatus.Cancelled,
        _ => throw new ArgumentOutOfRangeException(nameof(final), final, "a task is released only by a terminal run status"),
    };

    private static async Task<IReadOnlyList<FiringStart>> FreeTriggerSlotAsync(
        NpgsqlConnection conn, NpgsqlTransaction tx, Guid taskId, CancellationToken ct)
    {
        var owner = await conn.QuerySingleOrDefaultAsync<(Guid TriggerId, Guid FiringId)?>(new CommandDefinition(
            """
            SELECT f.trigger_id AS TriggerId, f.id AS FiringId
              FROM tasks t JOIN trigger_firings f ON f.id = t.trigger_firing_id WHERE t.id = @taskId
            """, new { taskId }, tx, cancellationToken: ct));
        if (owner is not { } o)
            return [];
        var decision = await TriggerRuntimeTransaction.ApplyAsync(conn, tx, o.TriggerId, new FiringInput.RunFinished(o.FiringId), ct);
        return decision.HasValue ? TriggerRuntimeTransaction.StartsOf(o.TriggerId, decision.Value) : [];
    }
}
