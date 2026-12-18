using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;

namespace FactoryOrchestrator.Application.Tasks;

public sealed record CancelTaskResult(Guid TaskId, IReadOnlyList<Guid> CancelledRunIds);

public enum CancelTaskFailureKind { NotFound, AlreadyEnded }

public sealed record CancelTaskFailure(CancelTaskFailureKind Kind, string Detail);

public record CancelTaskCommand(Guid TaskId) : ICommand<Result<CancelTaskResult, CancelTaskFailure>>;

public sealed class CancelTaskHandler(
    ITaskRepository tasks,
    ITaskCancelCascade cascade) : ICommandHandler<CancelTaskCommand, Result<CancelTaskResult, CancelTaskFailure>>
{
    public async ValueTask<Result<CancelTaskResult, CancelTaskFailure>> Handle(CancelTaskCommand cmd, CancellationToken ct)
    {
        var cancellable = CheckCancellable(cmd.TaskId, await tasks.GetByIdAsync(cmd.TaskId, ct));
        if (cancellable.IsFailure)
            return cancellable.Error;
        var cascaded = await cascade.CancelAsync(cmd.TaskId, ct);
        return new CancelTaskResult(cmd.TaskId, cascaded.CancelledRunIds);
    }

    private static UnitResult<CancelTaskFailure> CheckCancellable(Guid taskId, Maybe<FactoryTask> task)
    {
        if (task.HasNoValue)
            return UnitResult.Failure(new CancelTaskFailure(CancelTaskFailureKind.NotFound, $"Task {taskId} not found"));
        return task.Value.Status is FactoryTaskStatus.Completed or FactoryTaskStatus.Failed or FactoryTaskStatus.Cancelled
            ? UnitResult.Failure(new CancelTaskFailure(CancelTaskFailureKind.AlreadyEnded, $"Task is already {task.Value.Status}"))
            : UnitResult.Success<CancelTaskFailure>();
    }
}
