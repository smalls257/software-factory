using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;

namespace FactoryOrchestrator.Application.Projects;

public record ListProjectsQuery(ProjectStatus? Status = null) : IQuery<IReadOnlyList<Project>>;

public sealed class ListProjectsHandler(IProjectRepository projects) : IQueryHandler<ListProjectsQuery, IReadOnlyList<Project>>
{
    public async ValueTask<IReadOnlyList<Project>> Handle(ListProjectsQuery query, CancellationToken ct) =>
        await projects.ListAsync(query.Status, ct);
}
