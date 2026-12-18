using Dapper;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Options;
using Npgsql;

namespace FactoryOrchestrator.Infrastructure.Persistence;

/// <summary>
/// Single owner of writes to <c>tasks.status</c>. A non-NULL <c>claim_id</c> means the task is
/// currently owned: every write into Running sets one, every other transition out of Running
/// clears it. All transitions flow through here so
/// the MaxConcurrency cap is enforced atomically and uniformly.
/// </summary>
public sealed class TaskQueue(
    NpgsqlDataSource dataSource,
    IOptions<SchedulerOptions> options,
    ILogger<TaskQueue> logger) : ITaskQueue
{
    // Arbitrary fixed key for pg_advisory_xact_lock. Serializes claim transactions
    // so the COUNT-then-UPDATE inside TryClaimRunSlotAsync cannot race.
    private const long ClaimAdvisoryLockKey = 7421337;

    // The runs that still hold their task: a run's end, in its own transaction, releases the task.
    private static readonly string[] OpenRunStatuses =
        [RunStatusWire.ToWire(RunStatus.Queued), RunStatusWire.ToWire(RunStatus.Running), RunStatusWire.ToWire(RunStatus.WaitingGate)];

    private const string ReleaseSql = """
        UPDATE tasks SET status=@status::text, claim_id=NULL, updated_at=now()
        WHERE id = @id AND (
            status = 'Running'
            OR (@status::text = 'Cancelled' AND status IN ('Queued','Hold'))
        )
        RETURNING id
        """;

    private const string ReleaseRunTaskSql = """
        UPDATE tasks t SET status=@status::text, claim_id=NULL, updated_at=now()
        FROM runs r
        WHERE r.id = @runId AND t.id = r.task_id AND t.status = 'Running'
          AND t.claim_id IS NOT DISTINCT FROM r.claim_id
        RETURNING t.id
        """;

    // Every write that begins an attempt (claim, submitted Begin, rewind takeover, requeue) sets
    // failure_reason=NULL: the column is non-null only while the latest attempt failed before a run started.
    private const string FailUnstartedSql = """
        UPDATE tasks SET status='Failed', failure_reason=@reason, claim_id=NULL, updated_at=now()
        WHERE id = @id AND status = 'Running'
        RETURNING id
        """;

    private const string ReleaseUnderClaimSql = """
        UPDATE tasks SET status=@status::text, claim_id=NULL, updated_at=now()
        WHERE id = @taskId AND status = 'Running' AND claim_id IS NOT DISTINCT FROM @claimId
        RETURNING id
        """;

    private const string ReleaseOrphanedSql = """
        UPDATE tasks SET status='Failed', orphan_released_at=now(), claim_id=NULL, updated_at=now()
        WHERE status = 'Running' AND source_run_id IS NULL AND updated_at < now() - @staleAfter
          AND NOT EXISTS (SELECT 1 FROM runs r WHERE r.task_id = tasks.id AND r.status = ANY(@openStatuses))
        RETURNING id
        """;

    /// <summary>
    /// Fails every Queued or Held task that transitively depends on a failed task. The walk goes
    /// only through tasks it fails: a dependent already Running or ended has its own end to
    /// cascade from, and a task behind it is not doomed by this failure alone.
    /// </summary>
    public const string CascadeFailureToDependentsSql = """
        WITH RECURSIVE doomed(id) AS (
            SELECT d.task_id
            FROM task_dependencies d JOIN tasks t ON t.id = d.task_id
            WHERE d.depends_on = ANY(@failedIds) AND t.status IN ('Queued','Hold')
          UNION
            SELECT d.task_id
            FROM task_dependencies d
            JOIN doomed x ON d.depends_on = x.id
            JOIN tasks t ON t.id = d.task_id
            WHERE t.status IN ('Queued','Hold')
        )
        UPDATE tasks SET status='Failed', claim_id=NULL, updated_at=now()
        WHERE id IN (SELECT id FROM doomed)
        RETURNING id
        """;

    private readonly SchedulerOptions _opts = options.Value;

    public async Task<TaskClaimState?> GetClaimStateAsync(Guid taskId, CancellationToken ct = default)
    {
        await using var conn = await dataSource.OpenConnectionAsync(ct);
        var found = await conn.QuerySingleOrDefaultAsync<(string Status, Guid? Claim)?>(new CommandDefinition(
            "SELECT status, claim_id FROM tasks WHERE id = @taskId", new { taskId }, cancellationToken: ct));
        return found is { } row ? new TaskClaimState(Enum.Parse<FactoryTaskStatus>(row.Status), row.Claim) : null;
    }

    public async Task EnqueueAsync(Guid taskId, CancellationToken ct = default)
    {
        await using var conn = await dataSource.OpenConnectionAsync(ct);
        var rows = await conn.ExecuteAsync(
            """
            UPDATE tasks SET status='Queued', updated_at=now()
            WHERE id = @id AND status IN ('Hold','Queued')
            """,
            new { id = taskId });
        logger.LogInformation("TaskQueue.Enqueue task={TaskId} rows={Rows}", taskId, rows);
    }

    public async Task<RunSlotClaim> TryClaimRunSlotAsync(Guid taskId, Guid claimId, CancellationToken ct = default)
    {
        await using var conn = await dataSource.OpenConnectionAsync(ct);
        // `await using` on the transaction ensures Npgsql rolls back automatically if a
        // statement throws before CommitAsync is reached — no explicit RollbackAsync needed.
        await using var tx = await conn.BeginTransactionAsync(ct);
        // Serialize concurrent claims: advisory lock is auto-released when the transaction ends.
        await conn.ExecuteAsync("SELECT pg_advisory_xact_lock(@key)",
            new { key = ClaimAdvisoryLockKey }, transaction: tx);
        var claim = await ClaimUnderCapAsync(conn, tx, taskId, claimId, _opts.MaxConcurrency);
        await tx.CommitAsync(ct);
        LogClaim(taskId, claim);
        return claim;
    }

    // Queued only: the scheduler lists Queued tasks, and one moved since (to Hold, or to Running
    // by a submission's Begin) must not be claimed and started. A claim that does not land is
    // told apart, so the scheduler stops its cycle only on a full cap. The task row is locked
    // first and the label read from it: under READ COMMITTED a statement's snapshot can predate
    // a change the row lock then waits for, and a label from that snapshot would call a task
    // cancelled meanwhile CapFull. With the row locked and Queued, only the cap can refuse.
    private static async Task<RunSlotClaim> ClaimUnderCapAsync(NpgsqlConnection conn, NpgsqlTransaction tx, Guid taskId, Guid claimId, int cap)
    {
        var status = await conn.ExecuteScalarAsync<string?>(
            "SELECT status FROM tasks WHERE id = @id FOR UPDATE", new { id = taskId }, transaction: tx);
        if (status != "Queued")
            return RunSlotClaim.NoLongerQueued;
        var claimed = await conn.ExecuteAsync(
            """
            UPDATE tasks SET status='Running', claim_id=@claimId, failure_reason=NULL, updated_at=now()
            WHERE id = @id
              AND (SELECT COUNT(*) FROM tasks
                   WHERE status='Running' AND source_run_id IS NULL) < @cap
            """,
            new { id = taskId, cap, claimId }, transaction: tx);
        return claimed > 0 ? RunSlotClaim.Claimed : RunSlotClaim.CapFull;
    }

    // Information, not Debug: a denial means scheduled work is waiting on capacity -- possibly
    // on slots held by submitted runs, which occupy the cap without being gated by it.
    private void LogClaim(Guid taskId, RunSlotClaim claim)
    {
        if (claim == RunSlotClaim.Claimed)
            logger.LogInformation("TaskQueue.Claim task={TaskId} cap={Cap}", taskId, _opts.MaxConcurrency);
        else if (claim == RunSlotClaim.CapFull)
            logger.LogInformation("TaskQueue.Claim DENIED task={TaskId} cap={Cap}", taskId, _opts.MaxConcurrency);
        else
            logger.LogInformation("TaskQueue.Claim SKIPPED task={TaskId}: no longer Queued", taskId);
    }

    // A compare-and-set on the status the submission read: between that read and this write the
    // task may have been enqueued and claimed by the scheduler, and moving it to Running then
    // would start a second run beside the scheduler's. On a Running task it only re-asserts the
    // submission's own claim (a repeat of it): any other claim is a live run, never taken over.
    public async Task<bool> BeginSubmittedRunAsync(Guid taskId, FactoryTaskStatus expected, Guid submission, CancellationToken ct = default)
    {
        await using var conn = await dataSource.OpenConnectionAsync(ct);
        var rows = await conn.ExecuteAsync(new CommandDefinition(
            """
            UPDATE tasks SET status='Running', claim_id=@submission, orphan_released_at=NULL, failure_reason=NULL, updated_at=now()
            WHERE id = @id AND status = @expected::text
              AND (status <> 'Running' OR claim_id = @submission)
            """,
            new { id = taskId, expected = expected.ToString(), submission }, cancellationToken: ct));
        logger.LogInformation("TaskQueue.BeginSubmittedRun task={TaskId} expected={Expected} rows={Rows}", taskId, expected, rows);
        return rows > 0;
    }

    // Only the submission whose Begin made the task Running may undo it: any other write into
    // Running (a scheduler claim, a rewind) sets a fresh claim_id, so a stale restore matches nothing.
    public async Task<bool> RestoreAfterUnstartedRunAsync(Guid taskId, FactoryTaskStatus prior, Guid submission, CancellationToken ct = default,
        DateTime? orphanReleasedAt = null)
    {
        await using var conn = await dataSource.OpenConnectionAsync(ct);
        var rows = await conn.ExecuteAsync(new CommandDefinition(
            """
            UPDATE tasks SET status=@prior::text, claim_id=NULL, orphan_released_at=@orphanReleasedAt, updated_at=now()
            WHERE id = @id AND status = 'Running' AND claim_id = @submission
            """,
            new { id = taskId, prior = prior.ToString(), submission, orphanReleasedAt }, cancellationToken: ct));
        logger.LogInformation("TaskQueue.RestoreAfterUnstartedRun task={TaskId} prior={Prior} rows={Rows}", taskId, prior, rows);
        return rows > 0;
    }

    public async Task<bool> ReleaseAsync(Guid taskId, FactoryTaskStatus terminal, CancellationToken ct = default)
    {
        EnsureTerminal(terminal, nameof(ReleaseAsync));
        await using var conn = await dataSource.OpenConnectionAsync(ct);
        var released = await ReleaseCascadingAsync(conn, ReleaseSql, new { id = taskId, status = terminal.ToString() }, terminal, ct);
        LogRelease(taskId, terminal, released);
        return released;
    }

    public async Task<bool> FailUnstartedAsync(Guid taskId, string reason, CancellationToken ct = default)
    {
        await using var conn = await dataSource.OpenConnectionAsync(ct);
        var failed = await ReleaseCascadingAsync(conn, FailUnstartedSql, new { id = taskId, reason }, FactoryTaskStatus.Failed, ct);
        LogRelease(taskId, FactoryTaskStatus.Failed, failed);
        return failed;
    }

    // The release and the failure of its dependents commit together (see FailDependentsAsync).
    private async Task<bool> ReleaseCascadingAsync(NpgsqlConnection conn, string sql, object args, FactoryTaskStatus terminal, CancellationToken ct)
    {
        await using var tx = await conn.BeginTransactionAsync(ct);
        var released = (await conn.QueryAsync<Guid>(new CommandDefinition(sql, args, tx, cancellationToken: ct))).ToList();
        if (released.Count > 0 && terminal == FactoryTaskStatus.Failed)
            await FailDependentsAsync(conn, tx, released, ct);
        await tx.CommitAsync(ct);
        return released.Count > 0;
    }

    private void LogRelease(Guid taskId, FactoryTaskStatus terminal, bool released)
    {
        if (!released)
            logger.LogWarning("TaskQueue.Release task={TaskId} terminal={Terminal}: no rows updated (task not in eligible state)",
                taskId, terminal);
        else
            logger.LogInformation("TaskQueue.Release task={TaskId} terminal={Terminal}", taskId, terminal);
    }

    /// <summary>
    /// Releases a task under its run's claim inside a caller-owned transaction (RunTerminalTransition),
    /// cascading failure to transitive Queued/Hold dependents when the run failed. Kept here so
    /// every write to tasks.status stays inside TaskQueue (ORCH-QUEUE-R004).
    /// </summary>
    internal static async Task ReleaseRunTaskInTxAsync(
        NpgsqlConnection conn, NpgsqlTransaction tx, Guid taskId, Guid? claimId, FactoryTaskStatus terminal, CancellationToken ct)
    {
        EnsureTerminal(terminal, nameof(ReleaseRunTaskInTxAsync));
        var released = (await conn.QueryAsync<Guid>(new CommandDefinition(
            ReleaseUnderClaimSql, new { taskId, claimId, status = terminal.ToString() }, tx, cancellationToken: ct))).ToList();
        if (released.Count > 0 && terminal == FactoryTaskStatus.Failed)
            await conn.ExecuteAsync(new CommandDefinition(
                CascadeFailureToDependentsSql, new { failedIds = released.ToArray() }, tx, cancellationToken: ct));
    }

    // A task that can no longer complete must not leave its dependents Queued behind a
    // dependency that never reaches Completed: the unblock predicate would hold them for ever.
    // Same transaction as the failure, so a reader never sees the upstream failed and a
    // dependent still waiting on it.
    private async Task FailDependentsAsync(NpgsqlConnection conn, NpgsqlTransaction tx, IReadOnlyCollection<Guid> failedIds, CancellationToken ct)
    {
        var doomed = (await conn.QueryAsync<Guid>(new CommandDefinition(CascadeFailureToDependentsSql,
            new { failedIds = failedIds.ToArray() }, tx, cancellationToken: ct))).ToList();
        if (doomed.Count > 0)
            logger.LogInformation("TaskQueue.CascadeFailure upstream={Upstream} failedDependents={Dependents}",
                string.Join(",", failedIds), string.Join(",", doomed));
    }

    // Keyed on the run, not the task: the task is released only while it is still under the
    // claim its run was started under (recorded on the run row). A task requeued and claimed
    // again -- even before the old run wrote its row, and with the new run's row perhaps not yet
    // written -- has a new claim, so an old run ending (completed, failed, cancelled, or
    // recovered by the monitor) cannot release the new attempt.
    // IS NOT DISTINCT FROM: a task born Running under no claim and its run both carry none,
    // and still match.
    public async Task<RunTaskRelease> ReleaseRunTaskAsync(Guid runId, FactoryTaskStatus terminal, CancellationToken ct = default)
    {
        EnsureTerminal(terminal, nameof(ReleaseRunTaskAsync));
        await using var conn = await dataSource.OpenConnectionAsync(ct);
        var released = await ReleaseCascadingAsync(conn, ReleaseRunTaskSql, new { runId, status = terminal.ToString() }, terminal, ct);
        logger.LogInformation("TaskQueue.ReleaseRunTask run={RunId} terminal={Terminal} released={Released}", runId, terminal, released);
        return released ? RunTaskRelease.Done : await WhyNotReleasedAsync(conn, runId, ct);
    }

    // A claim, not a status, changes hands: the task stays Running, now owned by the run that
    // takes over, so the superseded run's own end (it sees its cancellation as a failure) releases
    // nothing. The holder is the task's one open run: NULL matching NULL must not let an ended
    // run (or one of two open ones) hand away a task a live run holds.
    public async Task<bool> HandOverClaimAsync(Guid taskId, Guid holderRunId, Guid? fromClaim, Guid? toClaim, CancellationToken ct = default)
    {
        await using var conn = await dataSource.OpenConnectionAsync(ct);
        var rows = await conn.ExecuteAsync(new CommandDefinition(
            """
            UPDATE tasks SET claim_id=@toClaim, updated_at=now()
            WHERE id = @taskId AND status = 'Running' AND claim_id IS NOT DISTINCT FROM @fromClaim
              AND EXISTS (SELECT 1 FROM runs r WHERE r.id = @holderRunId AND r.task_id = @taskId AND r.status = ANY(@openStatuses))
              AND NOT EXISTS (SELECT 1 FROM runs r WHERE r.task_id = @taskId AND r.id <> @holderRunId AND r.status = ANY(@openStatuses))
            """,
            new { taskId, holderRunId, fromClaim, toClaim, openStatuses = OpenRunStatuses }, cancellationToken: ct));
        logger.LogInformation("TaskQueue.HandOverClaim task={TaskId} holder={HolderRunId} from={FromClaim} to={ToClaim} rows={Rows}",
            taskId, holderRunId, fromClaim, toClaim, rows);
        return rows > 0;
    }

    // A write into Running, like a submission's Begin: it sets the rewind's claim and clears the
    // orphan mark, returning the mark it cleared (a failed start restores it). Only from an ended status: never over a Running task (P1: that is another
    // run's, or the source's to hand over), never a Queued or Held one (the scheduler's, waiting
    // on its queue or its dependencies), never a firing's task (P3).
    public async Task<RewindReentry> TakeOverEndedTaskForRewindAsync(Guid taskId, FactoryTaskStatus observed, Guid rewindClaim, CancellationToken ct = default)
    {
        if (observed == FactoryTaskStatus.Running)
            throw new ArgumentException("a Running task is handed over, not taken over from an ended run", nameof(observed));
        await using var conn = await dataSource.OpenConnectionAsync(ct);
        var clearedMarks = (await conn.QueryAsync<DateTime?>(new CommandDefinition(
            """
            WITH before AS (SELECT id, orphan_released_at FROM tasks WHERE id = @taskId FOR UPDATE)
            UPDATE tasks t SET status='Running', claim_id=@rewindClaim, orphan_released_at=NULL, failure_reason=NULL, updated_at=now()
            FROM before
            WHERE t.id = before.id AND t.status = @observed::text AND t.status IN ('Completed','Failed','Cancelled')
              AND t.trigger_firing_id IS NULL
            RETURNING before.orphan_released_at
            """,
            new { taskId, observed = observed.ToString(), rewindClaim }, cancellationToken: ct))).ToList();
        logger.LogInformation("TaskQueue.TakeOverEndedTaskForRewind task={TaskId} observed={Observed} claim={Claim} rows={Rows}",
            taskId, observed, rewindClaim, clearedMarks.Count);
        return new RewindReentry(clearedMarks.Count > 0, clearedMarks.FirstOrDefault());
    }

    // A release only ever ends a task; anything else is a caller bug, refused before any write.
    private static void EnsureTerminal(FactoryTaskStatus terminal, string release)
    {
        if (terminal is not (FactoryTaskStatus.Completed or FactoryTaskStatus.Failed or FactoryTaskStatus.Cancelled))
            throw new ArgumentException($"{release} only accepts terminal statuses, got {terminal}", nameof(terminal));
    }

    private static async Task<RunTaskRelease> WhyNotReleasedAsync(NpgsqlConnection conn, Guid runId, CancellationToken ct)
    {
        var found = await conn.QuerySingleOrDefaultAsync<(string? TaskStatus, Guid? TaskClaim, Guid? RunClaim, bool HeldByItsRewind)>(new CommandDefinition(
            """
            SELECT t.status, t.claim_id, r.claim_id,
                   EXISTS (SELECT 1 FROM runs rw WHERE rw.rewound_from_run_id = r.id AND rw.claim_id = t.claim_id)
            FROM runs r LEFT JOIN tasks t ON t.id = r.task_id WHERE r.id = @runId
            """,
            new { runId }, cancellationToken: ct));
        var status = found.TaskStatus is { } s ? Enum.Parse<FactoryTaskStatus>(s) : (FactoryTaskStatus?)null;
        return new RunTaskRelease(false, status, found.TaskClaim, found.RunClaim) { HeldByItsRewind = found.HeldByItsRewind };
    }

    public async Task<int> RequeueAsync(Guid taskId, RerunStart? startFrom = null, CancellationToken ct = default)
    {
        await using var conn = await dataSource.OpenConnectionAsync(ct);
        var rows = await conn.ExecuteAsync(
            """
            UPDATE tasks SET status='Queued', orphan_released_at=NULL, claim_id=NULL, failure_reason=NULL, updated_at=now(),
                loop_params_json = CASE @startFrom
                    WHEN 'SavedWork' THEN COALESCE(loop_params_json, '{}'::jsonb) || '{"start_from":"saved_work"}'::jsonb
                    WHEN 'Main' THEN loop_params_json - 'start_from'
                    ELSE loop_params_json END
            WHERE id = @id AND status IN ('Running','Failed','Cancelled') AND trigger_firing_id IS NULL
            """,
            new { id = taskId, startFrom = startFrom?.ToString() });
        logger.LogInformation("TaskQueue.Requeue task={TaskId} rows={Rows}", taskId, rows);
        return rows;
    }

    // The rule: a top-level task (source_run_id IS NULL -- what the concurrency cap counts)
    // Running and untouched past staleAfter, with no open run, is released Failed and marked.
    // A claim whose process died before its run was written would otherwise hold a cap slot
    // for ever. A run's own end releases its task in the same transaction, so a closed run
    // never explains a Running task. One transaction: the release and the failure of its
    // dependents cannot be split, and an open run landing mid-statement keeps its task.
    public async Task<IReadOnlyList<Guid>> ReleaseOrphanedRunningTasksAsync(TimeSpan staleAfter, CancellationToken ct = default)
    {
        await using var conn = await dataSource.OpenConnectionAsync(ct);
        await using var tx = await conn.BeginTransactionAsync(ct);
        var released = (await conn.QueryAsync<Guid>(new CommandDefinition(ReleaseOrphanedSql,
            new { staleAfter, openStatuses = OpenRunStatuses }, tx, cancellationToken: ct))).ToList();
        if (released.Count > 0)
            await FailDependentsAsync(conn, tx, released, ct);
        await tx.CommitAsync(ct);
        return released;
    }

    public async Task<int> CancelByStatusAsync(FactoryTaskStatus status, CancellationToken ct = default)
    {
        await using var conn = await dataSource.OpenConnectionAsync(ct);
        var rows = await conn.ExecuteAsync(
            "UPDATE tasks SET status='Cancelled', orphan_released_at=NULL, claim_id=NULL, updated_at=now() WHERE status = @status",
            new { status = status.ToString() });
        logger.LogInformation("TaskQueue.CancelByStatus status={Status} rows={Rows}", status, rows);
        return rows;
    }
}
