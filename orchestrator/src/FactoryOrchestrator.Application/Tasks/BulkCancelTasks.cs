using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;

namespace FactoryOrchestrator.Application.Tasks;

public record BulkCancelTasksCommand(FactoryTaskStatus Status) : ICommand<Result<int>>;

public sealed class BulkCancelTasksHandler(
    ITaskQueue queue,
    ITaskRepository tasks,
    ITaskCancelCascade cascade) : ICommandHandler<BulkCancelTasksCommand, Result<int>>
{
    public async ValueTask<Result<int>> Handle(BulkCancelTasksCommand cmd, CancellationToken ct) => cmd.Status switch
    {
        FactoryTaskStatus.Queued => await queue.CancelByStatusAsync(FactoryTaskStatus.Queued, ct),
        FactoryTaskStatus.Running => await CancelRunningAsync(ct),
        _ => Result.Failure<int>("Can only bulk-cancel Queued or Running tasks"),
    };

    // One by one, never one UPDATE: each Running task has a run whose worker must be told, and
    // whose Trigger slot the run's own cancel settles.
    private async Task<int> CancelRunningAsync(CancellationToken ct)
    {
        var running = await tasks.ListAsync(FactoryTaskStatus.Running, ct: ct);
        foreach (var task in running)
            await cascade.CancelAsync(task.Id, ct);
        return running.Count;
    }
}
