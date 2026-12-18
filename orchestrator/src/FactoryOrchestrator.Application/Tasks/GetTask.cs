using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;

namespace FactoryOrchestrator.Application.Tasks;

public record GetTaskQuery(Guid TaskId) : IQuery<FactoryTask?>;

public sealed class GetTaskHandler(ITaskRepository tasks) : IQueryHandler<GetTaskQuery, FactoryTask?>
{
    public async ValueTask<FactoryTask?> Handle(GetTaskQuery query, CancellationToken ct)
    {
        var task = await tasks.GetByIdAsync(query.TaskId, ct);
        return task.HasValue ? task.Value : null;
    }
}
