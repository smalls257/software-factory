using CSharpFunctionalExtensions;
using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Application.Tasks;

/// What a task cancel reached: the open runs it cancelled (none for a task that never started one).
public sealed record CascadedTaskCancel(IReadOnlyList<Guid> CancelledRunIds);

/// <summary>
/// The task-level stop. A run's cancel is its own Postgres transaction (it releases the task and
/// settles the Trigger slot there), so a task cancel is: cancel each open run through
/// <see cref="IRunControl"/>, then end the task itself when no run did. Shared by the task cancel,
/// the bulk cancel and a requeue of a Running task -- a task stopped any other way would keep a
/// worker executing a run its task no longer owns.
/// </summary>
public interface ITaskCancelCascade
{
    /// Cancels every open run of the task and hands the Trigger firings they free to their starter.
    Task<IReadOnlyList<Guid>> CancelOpenRunsAsync(Guid taskId, CancellationToken ct);

    /// <see cref="CancelOpenRunsAsync"/>, then the task ended Cancelled and the status change announced.
    Task<CascadedTaskCancel> CancelAsync(Guid taskId, CancellationToken ct);
}

public sealed class TaskCancelCascade(
    ITaskRunLookup runs,
    IRunControl runControl,
    IFiringStarts firingStarts,
    ITaskQueue queue,
    ITaskStatusNotifier statusNotifier,
    ILogger<TaskCancelCascade> logger) : ITaskCancelCascade
{
    private const string CancelReason = "task cancelled";

    public async Task<CascadedTaskCancel> CancelAsync(Guid taskId, CancellationToken ct)
    {
        var cancelledRunIds = await CancelOpenRunsAsync(taskId, ct);
        // A cancelled run released its task in the same transaction; releasing again would only
        // log a miss. Without one (never started, or already ended) the task is still to end.
        if (cancelledRunIds.Count == 0)
            await queue.ReleaseAsync(taskId, FactoryTaskStatus.Cancelled, ct);
        await statusNotifier.NotifyTaskStatusChangedAsync(taskId, FactoryTaskStatus.Cancelled.ToString(), ct);
        return new CascadedTaskCancel(cancelledRunIds);
    }

    public async Task<IReadOnlyList<Guid>> CancelOpenRunsAsync(Guid taskId, CancellationToken ct)
    {
        var cancelledRunIds = new List<Guid>();
        var freedFirings = new List<FiringStart>();
        foreach (var run in await OpenRunsAsync(taskId, ct))
            await CancelRunAsync(run.Id, cancelledRunIds, freedFirings, ct);
        if (freedFirings.Count > 0)
            await firingStarts.StartAsync(freedFirings, ct);
        return cancelledRunIds;
    }

    private async Task CancelRunAsync(Guid runId, List<Guid> cancelledRunIds, List<FiringStart> freedFirings, CancellationToken ct)
    {
        var cancellation = await runControl.CancelAsync(runId, CancelReason, ct);
        if (cancellation.IsFailure) { LogRefusedCancel(runId, cancellation.Error); return; }
        cancelledRunIds.Add(runId);
        freedFirings.AddRange(cancellation.Value.PendingStarts);
    }

    private async Task<List<Run>> OpenRunsAsync(Guid taskId, CancellationToken ct) =>
        (await runs.ListAsync(taskId, ct)).Where(r => !RunStatusWire.IsTerminal(r.Status)).ToList();

    // Not an error for the cancel: a run that ended or vanished between the read and the write
    // needs no cancelling. Logged so a refused cancel is never invisible.
    private void LogRefusedCancel(Guid runId, RunControlFailure failure) =>
        logger.LogWarning("Run {RunId} was not cancelled with its task: {Kind} {Detail}", runId, failure.Kind, failure.Detail);
}
