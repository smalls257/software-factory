using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;

namespace FactoryOrchestrator.Application.Projects;

public record UpdateProjectCommand(Guid ProjectId, string Name, string Description) : ICommand;

public sealed class UpdateProjectHandler(IProjectRepository projects) : ICommandHandler<UpdateProjectCommand>
{
    public async ValueTask<Unit> Handle(UpdateProjectCommand cmd, CancellationToken ct)
    {
        var projectMaybe = await projects.GetByIdAsync(cmd.ProjectId, ct);
        if (projectMaybe.HasNoValue)
            throw new KeyNotFoundException($"Project {cmd.ProjectId} not found");
        var project = projectMaybe.Value;

        project.Name = cmd.Name;
        project.Description = cmd.Description;
        await projects.UpdateAsync(project, ct);
        return Unit.Value;
    }
}
