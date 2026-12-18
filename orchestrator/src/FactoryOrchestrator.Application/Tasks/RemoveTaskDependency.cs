using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;

namespace FactoryOrchestrator.Application.Tasks;

public record RemoveTaskDependencyCommand(Guid TaskId, Guid DependsOnId) : ICommand;

public sealed class RemoveTaskDependencyHandler(
    ITaskRepository tasks,
    ITaskDependencyGraph dependencies,
    ITaskQueue queue) : ICommandHandler<RemoveTaskDependencyCommand>
{
    public async ValueTask<Unit> Handle(RemoveTaskDependencyCommand cmd, CancellationToken ct)
    {
        await dependencies.RemoveDependencyAsync(cmd.TaskId, cmd.DependsOnId, ct);

        var taskMaybe = await tasks.GetByIdAsync(cmd.TaskId, ct);
        if (taskMaybe.HasNoValue) return Unit.Value;
        var task = taskMaybe.Value;

        // Task was on Hold waiting for deps; all deps now removed — hand to scheduler.
        if (task.Status == FactoryTaskStatus.Hold)
        {
            var remaining = await dependencies.GetDependenciesAsync(cmd.TaskId, ct);
            if (remaining.Count == 0)
                await queue.EnqueueAsync(cmd.TaskId, ct);
        }

        return Unit.Value;
    }
}
