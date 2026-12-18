using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;

namespace FactoryOrchestrator.Application.Tasks;

public record ListTasksQuery(
    FactoryTaskStatus? Status = null,
    string? Repo = null,
    Guid? ProjectId = null,
    string? Title = null,
    int? Limit = null,
    int? Offset = null) : IQuery<IReadOnlyList<FactoryTask>>;

public sealed class ListTasksHandler(ITaskRepository tasks) : IQueryHandler<ListTasksQuery, IReadOnlyList<FactoryTask>>
{
    public async ValueTask<IReadOnlyList<FactoryTask>> Handle(ListTasksQuery query, CancellationToken ct) =>
        await tasks.ListAsync(query.Status, query.Repo, query.ProjectId, query.Title, query.Limit, query.Offset, ct: ct);
}
