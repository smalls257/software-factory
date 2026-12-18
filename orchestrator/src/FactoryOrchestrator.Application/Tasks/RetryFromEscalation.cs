using CSharpFunctionalExtensions;
using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Exceptions;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;

namespace FactoryOrchestrator.Application.Tasks;

public enum RetryFromEscalationFailureKind { TaskNotFound, OwnedByTriggerFiring, NoRuns, NoCommitToResumeFrom }

public sealed record RetryFromEscalationFailure(RetryFromEscalationFailureKind Kind, string Detail);

/// <summary>
/// Reset a Failed task back onto the coder node. Finds the most recent run's
/// last successful commit-bearing step and rewinds to it with StartNode=coder,
/// so the run picks up from the last known-good branch state instead of
/// rerunning the whole Loop from scratch.
/// </summary>
public record RetryFromEscalationCommand(Guid TaskId) : ICommand<Result<RewindResult, RetryFromEscalationFailure>>;

public sealed class RetryFromEscalationHandler(
    ITaskRepository tasks,
    IRunRepository runs,
    IMediator mediator) : ICommandHandler<RetryFromEscalationCommand, Result<RewindResult, RetryFromEscalationFailure>>
{
    public async ValueTask<Result<RewindResult, RetryFromEscalationFailure>> Handle(RetryFromEscalationCommand cmd, CancellationToken ct)
    {
        var task = await tasks.GetByIdAsync(cmd.TaskId, ct);
        var refusal = RefuseUnlessRetryable(cmd.TaskId, task);
        if (refusal is not null)
            return refusal;
        var latestRun = (await runs.ListAsync(taskId: cmd.TaskId, ct: ct)).FirstOrDefault();
        if (latestRun is null)
            return Fail(RetryFromEscalationFailureKind.NoRuns, $"Task {cmd.TaskId} has no runs to retry");
        var anchorStep = await FindLastCommitStepAsync(latestRun.Id, ct);
        if (anchorStep is null)
            return Fail(RetryFromEscalationFailureKind.NoCommitToResumeFrom,
                $"Run {latestRun.Id} has no step with a commit SHA — cannot rewind to coder");
        return await mediator.Send(new RewindRunCommand(latestRun.Id, anchorStep.Id, "coder"), ct);
    }

    // Before anything else can refuse it: the answer for a firing's task is "re-fire".
    private static RetryFromEscalationFailure? RefuseUnlessRetryable(Guid taskId, Maybe<FactoryTask> task)
    {
        if (task.HasNoValue)
            return new(RetryFromEscalationFailureKind.TaskNotFound, $"Task {taskId} not found");
        return task.Value.TriggerFiringId is null
            ? null
            : new(RetryFromEscalationFailureKind.OwnedByTriggerFiring, TriggerFiringTaskRerunException.MessageFor(taskId));
    }

    private static Result<RewindResult, RetryFromEscalationFailure> Fail(RetryFromEscalationFailureKind kind, string detail) =>
        new RetryFromEscalationFailure(kind, detail);

    private async Task<RunStep?> FindLastCommitStepAsync(Guid runId, CancellationToken ct)
    {
        var steps = await runs.ListStepsAsync(runId, ct);
        return steps.Reverse().FirstOrDefault(s => !string.IsNullOrEmpty(s.CommitSha));
    }
}
