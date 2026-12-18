using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;

namespace FactoryOrchestrator.Application.Projects;

public record GetProjectQuery(Guid ProjectId) : IQuery<Project?>;

public sealed class GetProjectHandler(IProjectRepository projects) : IQueryHandler<GetProjectQuery, Project?>
{
    public async ValueTask<Project?> Handle(GetProjectQuery query, CancellationToken ct)
    {
        var projectMaybe = await projects.GetByIdAsync(query.ProjectId, ct);
        return projectMaybe.HasValue ? projectMaybe.Value : null;
    }
}
