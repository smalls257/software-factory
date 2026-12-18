using FactoryOrchestrator.Core.Exceptions;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Application.Runs;

/// What a rewind took and from whom, so a start that fails can give it back, including the
/// orphan sweep's mark a re-entry cleared.
public sealed record TaskTakeOver(Guid SourceRunId, Guid TaskId, FactoryTaskStatus Prior, Guid? SourceClaim, Guid RewindClaim)
{
    public DateTime? ClearedOrphanMark { get; init; }
}

/// Takes a rewind's task and gives it back when the rewind's run could not be queued.
public sealed class RewindTaskOwnership(ITaskQueue queue, ILogger logger)
{
    // The rewind takes the task under a claim of its own: cancelling the source run releases the
    // task only under the source's claim, so with the task moved to the rewind's claim the cancel
    // frees nothing the rewind holds. A task it cannot take -- Running under another claim,
    // changed since it was read, or a firing's -- refuses the rewind.
    public async Task<TaskTakeOver> TakeOverAsync(FactoryTask task, Run sourceRun, CancellationToken ct)
    {
        var takeOver = new TaskTakeOver(sourceRun.Id, task.Id, task.Status, sourceRun.ClaimId, Guid.NewGuid());
        var taken = await TakeAsync(takeOver, ct);
        if (!taken.Taken)
            throw new RewindTaskNotOwnedException(task.Id, sourceRun.Id);
        return takeOver with { ClearedOrphanMark = taken.OrphanReleasedAt };
    }

    // Undoes exactly the take: a handed-over task goes back to the source's claim, a re-entered
    // one to the status it was read in, with the orphan mark it carried. Not under a request's
    // token -- a cancelled request must not leave the task with a rewind that never started.
    public async Task<bool> GiveBackAsync(TaskTakeOver t)
    {
        var givenBack = t.Prior == FactoryTaskStatus.Running
            ? await queue.HandOverClaimAsync(t.TaskId, t.SourceRunId, t.RewindClaim, t.SourceClaim)
            : await queue.RestoreAfterUnstartedRunAsync(t.TaskId, t.Prior, t.RewindClaim, CancellationToken.None, t.ClearedOrphanMark);
        if (!givenBack)
            await ReportNotGivenBackAsync(t);
        return givenBack;
    }

    // Finding the task already in the given-back state is routine (a retried give-back);
    // anywhere else it left the rewind's claim for another owner, which is worth a Warning.
    private async Task ReportNotGivenBackAsync(TaskTakeOver t)
    {
        var now = await queue.GetClaimStateAsync(t.TaskId, CancellationToken.None);
        var givenBackState = t.Prior == FactoryTaskStatus.Running
            ? new TaskClaimState(FactoryTaskStatus.Running, t.SourceClaim)
            : new TaskClaimState(t.Prior, null);
        if (now == givenBackState)
            logger.LogInformation("Task {TaskId} was already given back ({Status} under claim {Claim})", t.TaskId, now.Value.Status, now.Value.ClaimId);
        else
            logger.LogWarning("Rewind did not start, and task {TaskId} could not be given back from claim {RewindClaim}: it is {State} instead",
                t.TaskId, t.RewindClaim, now);
    }

    private async Task<RewindReentry> TakeAsync(TaskTakeOver t, CancellationToken ct) =>
        t.Prior == FactoryTaskStatus.Running
            ? new RewindReentry(await queue.HandOverClaimAsync(t.TaskId, t.SourceRunId, t.SourceClaim, t.RewindClaim, ct), null)
            : await queue.TakeOverEndedTaskForRewindAsync(t.TaskId, t.Prior, t.RewindClaim, ct);
}
