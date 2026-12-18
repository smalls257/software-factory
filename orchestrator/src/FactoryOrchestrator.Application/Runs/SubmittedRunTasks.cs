using CSharpFunctionalExtensions;
using FactoryOrchestrator.Application.Tasks;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Application.Runs;

/// The task a submission committed to Running. PriorStatus is null when this attempt created
/// it, else the status the task had before (a reused task, or one an earlier attempt of the same
/// submission wrote): a run that does not start releases a created task Failed and puts any
/// other's status back -- leaving it Running if it already was, since its run may be live.
/// Submission is the claim the task is Running under -- written by this attempt's Begin, or into
/// a created task's row -- so only it can be undone (TaskQueue), and its run records it.
public sealed record CommittedTask(FactoryTask Task, FactoryTaskStatus? PriorStatus, Guid Submission);

/// The task side of a run submission: which existing task it reuses, writing or moving that
/// task to Running once nothing can reject the submission, and releasing it when no run starts.
public interface ISubmittedRunTasks
{
    /// Null for a fresh submission (no task_id).
    Task<Result<FactoryTask?, SubmitRunError>> FindToReuseAsync(SubmitRunRequest req, Guid projectId, CancellationToken ct);
    /// identity: set by a caller that may repeat the submission (a Trigger firing); its task id
    /// is the fresh task's, and every repeat claims under the same token, so a repeat finds the
    /// task the first attempt wrote and owns it again. Fails when the task is no longer the
    /// submission's to run (TaskOwnedByScheduler, TaskAlreadyRunning, TaskStatusChanged);
    /// nothing was written then.
    Task<Result<CommittedTask, SubmitRunError>> CommitAsync(SubmitRunRequest req, Guid projectId, FactoryTask? reusedTask, SubmissionIdentity? identity, CancellationToken ct);
    Task ReleaseUnstartedAsync(CommittedTask committed, string cause);
}

public sealed class SubmittedRunTasks(
    IProjectRepository projects, ITaskRepository tasks, ITaskClaim taskClaim, ITaskQueue queue, ILogger<SubmittedRunTasks> logger)
    : ISubmittedRunTasks
{
    private readonly SubmittedTaskBuilder builder = new(projects);
    // The run this handler starts is what executes the task, so the task is Running from here
    // on -- never Queued, which the scheduler would claim and start a second run for. Running
    // is also the only status a run's end moves to Completed/Failed, and the one the monitor's
    // orphan sweep releases from. It does not wait for the scheduler's concurrency cap:
    // SubmitRun was never cap-gated.
    public async Task<Result<CommittedTask, SubmitRunError>> CommitAsync(
        SubmitRunRequest req, Guid projectId, FactoryTask? reusedTask, SubmissionIdentity? identity, CancellationToken ct)
    {
        var submission = identity is null ? Guid.NewGuid() : SubmittedTaskBuilder.ClaimOf(identity);
        if (reusedTask is not { } reused)
            return await CreateOrResumeOwnedTaskAsync(req, projectId, identity, submission, ct);
        return await BeginOnStoredTaskAsync(reused, reused.Status, submission, ct);
    }

    // The single owner of a submission's own task: created here, or -- when an earlier attempt
    // of the same submission wrote it -- moved back to Running like a reused task, keeping the
    // status that attempt left (Failed if it released it; Running if its start's outcome was
    // unknown and its run may be live, which a failure here must then leave alone). Read first,
    // so a failed insert is known to be this attempt's: no row existed a moment before.
    private async Task<Result<CommittedTask, SubmitRunError>> CreateOrResumeOwnedTaskAsync(
        SubmitRunRequest req, Guid projectId, SubmissionIdentity? identity, Guid submission, CancellationToken ct)
    {
        var owned = await builder.BuildAsync(req, projectId, identity, submission, ct);
        var stored = await tasks.GetByIdAsync(owned.Id, ct);
        if (stored.HasValue)
            return await ResumeOwnedTaskAsync(owned, stored.Value, submission, ct);
        if (await CreateOwnedTaskAsync(new CommittedTask(owned, null, submission), ct))
            return new CommittedTask(owned, null, submission);
        // Another attempt's insert won the race; its row is born Running.
        return await BeginOnStoredTaskAsync(owned, FactoryTaskStatus.Running, submission, ct);
    }

    // Found Queued, the task was requeued after an earlier attempt released it: it is the
    // scheduler's now, and beginning it here would race the scheduler's claim. Found Running
    // under another claim (claimed since, or anyone else's), a live run this attempt does not
    // own holds it; under this submission's own claim, an earlier attempt left it. A Trigger
    // firing's task is resumed only by that firing's own submission.
    private async Task<Result<CommittedTask, SubmitRunError>> ResumeOwnedTaskAsync(
        FactoryTask owned, FactoryTask stored, Guid submission, CancellationToken ct)
    {
        if (stored.TriggerFiringId != owned.TriggerFiringId)
            return Result.Failure<CommittedTask, SubmitRunError>(SubmitRunError.TaskOwnedByTriggerFiring);
        if (stored.Status == FactoryTaskStatus.Queued)
            return Result.Failure<CommittedTask, SubmitRunError>(SubmitRunError.TaskOwnedByScheduler);
        if (stored.Status == FactoryTaskStatus.Running && stored.ClaimId != submission)
            return Result.Failure<CommittedTask, SubmitRunError>(SubmitRunError.TaskAlreadyRunning);
        return await BeginOnStoredTaskAsync(owned, stored.Status, submission, ct);
    }

    // A failure once the insert may have landed (a commit cancelled after it) releases the row
    // here: nothing else would before the monitor's orphan sweep, an hour on.
    private async Task<bool> CreateOwnedTaskAsync(CommittedTask created, CancellationToken ct)
    {
        try
        {
            return await taskClaim.TryCreateAsync(created.Task, ct);
        }
        catch (Exception ex)
        {
            await ReleaseKeepingCauseAsync(created, ex);
            throw;
        }
    }

    // Begin moves the task to Running only from the status read (a compare-and-set), so the
    // prior status is exactly statusRead. A Begin that landed and then threw (a cancelled
    // commit) is undone by this submission's own restore; one that never landed matches nothing.
    private async Task<Result<CommittedTask, SubmitRunError>> BeginOnStoredTaskAsync(
        FactoryTask task, FactoryTaskStatus statusRead, Guid submission, CancellationToken ct)
    {
        var committed = new CommittedTask(task, statusRead, submission);
        try
        {
            if (await queue.BeginSubmittedRunAsync(task.Id, statusRead, submission, ct))
                return committed;
            return Result.Failure<CommittedTask, SubmitRunError>(SubmitRunError.TaskStatusChanged);
        }
        catch (Exception ex)
        {
            await ReleaseKeepingCauseAsync(committed, ex);
            throw;
        }
    }

    // The commit's own failure is what the caller acts on; a release that also fails is logged, never replacing it.
    private async Task ReleaseKeepingCauseAsync(CommittedTask committed, Exception cause)
    {
        try
        {
            await ReleaseUnstartedAsync(committed, $"{cause.GetType().Name} while committing the task: {cause.Message}");
        }
        catch (Exception releasing)
        {
            logger.LogError(releasing, "Task {TaskId} could not be released after its commit failed ({Cause}); the orphan sweep will", committed.Task.Id, cause.Message);
        }
    }

    // CommitAsync made the task Running for a run that now will not exist. A task this
    // submission created has nothing else to release it, so it is released Failed. A reused
    // task gets its own status back: failing it would overwrite a Completed result, or fail
    // (and free the slot of) a task the scheduler is running live. CancellationToken.None: the
    // caller may have given up, but this row must not be left half-written.
    public async Task ReleaseUnstartedAsync(CommittedTask committed, string cause)
    {
        var outcome = await PutBackAsync(committed);
        logger.LogWarning("Submitted run for task {TaskId} did not start: {Cause}; {Outcome}", committed.Task.Id, cause, outcome);
    }

    // Describes what happened to the row, not what was intended: someone else may have moved
    // the task off Running meanwhile (a cancel), or moved it and claimed it again -- a restore
    // matches only this submission's own Begin -- and then nothing was written.
    private async Task<string> PutBackAsync(CommittedTask committed)
    {
        var taskId = committed.Task.Id;
        if (committed.PriorStatus is not { } reusedStatus)
            return await queue.ReleaseAsync(taskId, FactoryTaskStatus.Failed, CancellationToken.None)
                ? "task released as Failed" : "no Running row to release (its insert did not land, or it left Running since); nothing written";
        if (reusedStatus == FactoryTaskStatus.Running)
            return "task was already Running before this submission; left Running";
        return await queue.RestoreAfterUnstartedRunAsync(taskId, reusedStatus, committed.Submission, CancellationToken.None)
            ? $"task restored to {reusedStatus}"
            : "task is no longer Running, or Running but not under this submission (claimed by another since); left as it is";
    }

    // Null for a fresh submission (no task_id): its row is created by CommitAsync.
    public async Task<Result<FactoryTask?, SubmitRunError>> FindToReuseAsync(
        SubmitRunRequest req, Guid projectId, CancellationToken ct)
    {
        if (!string.IsNullOrEmpty(req.TaskId))
            return await ReuseExistingTaskAsync(req.TaskId!, projectId, ct);
        if (string.IsNullOrWhiteSpace(req.Task))
            return Result.Failure<FactoryTask?, SubmitRunError>(SubmitRunError.InvalidSubmission);
        return Result.Success<FactoryTask?, SubmitRunError>(null);
    }

    private async Task<Result<FactoryTask?, SubmitRunError>> ReuseExistingTaskAsync(
        string taskIdRaw, Guid projectId, CancellationToken ct)
    {
        if (!Guid.TryParse(taskIdRaw, out var id))
            return Result.Failure<FactoryTask?, SubmitRunError>(SubmitRunError.InvalidSubmission);
        var existing = await tasks.GetByIdAsync(id, ct);
        if (existing.HasNoValue)
            return Result.Failure<FactoryTask?, SubmitRunError>(SubmitRunError.TaskNotFound);
        if (existing.Value.ProjectId != projectId)
            return Result.Failure<FactoryTask?, SubmitRunError>(SubmitRunError.TaskProjectMismatch);
        return RefuseIfAnotherRunOwns(existing.Value);
    }

    // A caller naming a task cannot be a repeat of a submission (no identity reaches this
    // path), so a Running task is always another run's, and a Trigger firing's task -- which
    // runs only through its Trigger -- is never this caller's, whatever its status.
    private static Result<FactoryTask?, SubmitRunError> RefuseIfAnotherRunOwns(FactoryTask existing)
    {
        if (existing.TriggerFiringId is not null)
            return Result.Failure<FactoryTask?, SubmitRunError>(SubmitRunError.TaskOwnedByTriggerFiring);
        if (existing.Status == FactoryTaskStatus.Queued)
            return Result.Failure<FactoryTask?, SubmitRunError>(SubmitRunError.TaskOwnedByScheduler);
        if (existing.Status == FactoryTaskStatus.Running)
            return Result.Failure<FactoryTask?, SubmitRunError>(SubmitRunError.TaskAlreadyRunning);
        return existing;
    }
}
