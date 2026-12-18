using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Core.Interfaces;

/// <summary>
/// Single owner of writes to <c>tasks.status</c>. Every state transition flows through
/// this interface so the <see cref="SchedulerOptions.MaxConcurrency"/> cap is enforced
/// uniformly. Initial row creation (INSERT) remains in <c>ITaskRepository</c>; this
/// interface owns transitions only.
/// </summary>
public enum RunSlotClaim { Claimed, CapFull, NoLongerQueued }

/// A rewind's re-entry of an ended task. OrphanReleasedAt is the orphan sweep's mark the write
/// into Running cleared, carried so a rewind that fails to start can restore it with the status.
public readonly record struct RewindReentry(bool Taken, DateTime? OrphanReleasedAt);

/// What a run's release of its task found. Not released, it says what the task is instead --
/// still Running under another claim means a slot this run cannot free (worth a Warning) --
/// unless that claim is a rewind's of this very run (HeldByItsRewind): the rewind took the task
/// over before superseding the run, so every rewound run ends this way, by design;
/// already out of Running (released by the run's own activity, cancelled) holds nothing.
public readonly record struct RunTaskRelease(bool Released, FactoryTaskStatus? TaskStatus, Guid? TaskClaimId, Guid? RunClaimId)
{
    public static RunTaskRelease Done => new(true, null, null, null);
    public bool HeldByItsRewind { get; init; }
    public bool HeldUnderAnotherClaim => !Released && TaskStatus == FactoryTaskStatus.Running;
    public bool WarrantsWarning => HeldUnderAnotherClaim && !HeldByItsRewind;
}

/// A task's status and claim as they are now; read to tell a repeated write from a lost race.
public readonly record struct TaskClaimState(FactoryTaskStatus Status, Guid? ClaimId);

public interface ITaskQueue
{
    /// <summary>The task's status and claim now, or null when no such task.</summary>
    Task<TaskClaimState?> GetClaimStateAsync(Guid taskId, CancellationToken ct = default);

    /// <summary>
    /// Transition Hold -> Queued so the scheduler can pick the task up. Idempotent on Queued.
    /// </summary>
    Task EnqueueAsync(Guid taskId, CancellationToken ct = default);

    /// <summary>
    /// Scheduler-only. Atomic Queued -> Running claim under cap. Says why a claim did not happen:
    /// a full cap denies every later claim too, while a task no longer Queued (Held, won by a
    /// submission, Cancelled) says nothing about the tasks after it.
    /// </summary>
    /// <paramref name="claimId"/> is the token the claim writes; the caller hands it to the run it starts.
    Task<RunSlotClaim> TryClaimRunSlotAsync(Guid taskId, Guid claimId, CancellationToken ct = default);

    /// <summary>
    /// <paramref name="expected"/> -> Running for an existing task whose run SubmitRun is about
    /// to start directly, only if the task still has the status the submission read. That run
    /// executes the task, so the scheduler must never also claim it, and its completion releases
    /// the task from Running. Not cap-gated: SubmitRun never was. Records
    /// <paramref name="submission"/> as the Begin's owner.
    /// </summary>
    /// Returns false when the task no longer has <paramref name="expected"/> (or does not exist),
    /// or is Running under a claim other than <paramref name="submission"/>: nothing was written,
    /// and the submission must not start a run.
    Task<bool> BeginSubmittedRunAsync(Guid taskId, FactoryTaskStatus expected, Guid submission, CancellationToken ct = default);

    /// <summary>
    /// Running -> <paramref name="prior"/>: undoes <paramref name="submission"/>'s own
    /// <see cref="BeginSubmittedRunAsync"/> for a task whose submitted run did not start, leaving
    /// its real status (a Completed result, a Hold) as it was. A no-op unless the task is still
    /// Running under that same Begin.
    /// </summary>
    /// <paramref name="orphanReleasedAt"/> restores the orphan sweep's mark the write into Running
    /// cleared (a rewind that re-entered an orphan-released task), so the task still reads as one
    /// the sweep released.
    /// Returns false when nothing was restored.
    Task<bool> RestoreAfterUnstartedRunAsync(Guid taskId, FactoryTaskStatus prior, Guid submission, CancellationToken ct = default,
        DateTime? orphanReleasedAt = null);

    /// <summary>
    /// Terminal transition (Completed / Failed / Cancelled) by task id, for a caller with no run
    /// to bind it to (a task cancel, a submission whose run never started). A run ending releases
    /// through <see cref="ReleaseRunTaskAsync"/>. Frees a
    /// cap slot when the task is top-level (source_run_id IS NULL).
    /// </summary>
    /// A Failed release also fails the task's Queued and Held dependents (transitively), in the same
    /// transaction: nothing downstream may wait for ever on a task that cannot complete.
    /// Returns false when no row was in an eligible state, so nothing was released.
    Task<bool> ReleaseAsync(Guid taskId, FactoryTaskStatus terminal, CancellationToken ct = default);

    /// <summary>
    /// Running -> Failed for a claimed task whose run can never start (its loop cannot be pinned),
    /// recording <paramref name="reason"/> on the task row where the person looking at it sees it,
    /// and freeing its claim. Failed dependents cascade as in <see cref="ReleaseAsync"/>.
    /// Returns false when the task was no longer Running, so nothing was written.
    /// </summary>
    Task<bool> FailUnstartedAsync(Guid taskId, string reason, CancellationToken ct = default);

    /// <summary>
    /// Running -> <paramref name="terminal"/> for the task of a run that ended -- by its own
    /// worker end, a manual cancel, or the monitor's recovery -- only while the task
    /// is still under the claim that run was made under (a terminal status).
    /// </summary>
    /// Not released when the task has left Running or been claimed again since; the result then
    /// carries the task's status and both claims.
    Task<RunTaskRelease> ReleaseRunTaskAsync(Guid runId, FactoryTaskStatus terminal, CancellationToken ct = default);

    /// <summary>
    /// Moves a Running task from <paramref name="fromClaim"/> to <paramref name="toClaim"/>, only
    /// while it is still under <paramref name="fromClaim"/> (NULL matches NULL) and
    /// <paramref name="holderRunId"/> is the task's one open run -- a task born under no claim
    /// is shared by NULL, so the claim alone does not say which run holds it. For a run
    /// that takes over from another on the same task (a rewind): the run it supersedes then can
    /// no longer release the task. Status is unchanged. <paramref name="toClaim"/> is NULL only to
    /// give a task back to a source run that held it under no claim (a rewind that failed to start).
    /// </summary>
    /// Returns false when the task is not Running under <paramref name="fromClaim"/>, or
    /// <paramref name="holderRunId"/> is not its one open run; nothing written.
    Task<bool> HandOverClaimAsync(Guid taskId, Guid holderRunId, Guid? fromClaim, Guid? toClaim, CancellationToken ct = default);

    /// <summary>
    /// Moves a task that is out of Running (its run already ended) back to Running under
    /// <paramref name="rewindClaim"/>, for a rewind that becomes the task's attempt -- so the
    /// scheduler's cap counts it and the rewind's own end releases it. A compare-and-set on
    /// <paramref name="observed"/>, the status the rewind read: a task claimed since is another
    /// run's and is never taken over. Only Completed, Failed or Cancelled tasks are re-entered (Queued
    /// and Held ones are the scheduler's); a Trigger firing's task is refused (re-run by re-firing).
    /// </summary>
    /// Not Taken when the task is no longer <paramref name="observed"/>, is not ended, or is a firing's; nothing written.
    /// Throws <see cref="ArgumentException"/> for a Running <paramref name="observed"/>: that task is
    /// handed over (<see cref="HandOverClaimAsync"/>), never re-entered.
    Task<RewindReentry> TakeOverEndedTaskForRewindAsync(Guid taskId, FactoryTaskStatus observed, Guid rewindClaim, CancellationToken ct = default);

    /// <summary>
    /// Transition Running/Failed/Cancelled -> Queued for retry. Distinct from <see cref="EnqueueAsync"/>
    /// so logs can distinguish "first time queued" from "requeued for retry". Returns the
    /// affected row count so callers can distinguish a real requeue from a no-op on a
    /// non-re-runnable (e.g. Completed) task. Never requeues a Trigger firing's task
    /// (<see cref="FactoryTask.TriggerFiringId"/>): it is re-run by re-firing its Trigger.
    /// A null <paramref name="startFrom"/> keeps the choice already on the task, so undoing a
    /// claim whose run never started does not change what the person asked for.
    /// </summary>
    Task<int> RequeueAsync(Guid taskId, RerunStart? startFrom = null, CancellationToken ct = default);

    /// <summary>
    /// Running -> Failed for every top-level (cap-holding) task untouched for longer than
    /// <paramref name="staleAfter"/> that has no open run: a claim whose process died before the
    /// run was written holds a cap slot forever otherwise. Queued and Held dependents of a released
    /// task are failed with it, in the same transaction, so none waits on it for ever. The task
    /// is marked (orphan_released_at) so the operator can tell the sweep's judgement from a real
    /// failure. Returns the released task ids.
    /// </summary>
    Task<IReadOnlyList<Guid>> ReleaseOrphanedRunningTasksAsync(TimeSpan staleAfter, CancellationToken ct = default);

    /// <summary>Bulk terminal cancel of every task currently in <paramref name="status"/>.</summary>
    Task<int> CancelByStatusAsync(FactoryTaskStatus status, CancellationToken ct = default);
}
