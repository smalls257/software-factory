using FactoryOrchestrator.Core.Interfaces;
using Mediator;

namespace FactoryOrchestrator.Application.Projects;

public record QueueHeldTasksCommand(Guid ProjectId) : ICommand<int>;

public sealed class QueueHeldTasksHandler(
    ITaskProjectAssignment projectAssignment,
    ITaskQueue queue) : ICommandHandler<QueueHeldTasksCommand, int>
{
    public async ValueTask<int> Handle(QueueHeldTasksCommand cmd, CancellationToken ct)
    {
        var held = await projectAssignment.GetHeldByProjectAsync(cmd.ProjectId, ct);
        foreach (var task in held)
            await queue.EnqueueAsync(task.Id, ct);
        return held.Count;
    }
}
