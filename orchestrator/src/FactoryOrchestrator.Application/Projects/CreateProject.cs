using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;

namespace FactoryOrchestrator.Application.Projects;

public record CreateProjectCommand(
    string Name,
    string Description,
    string? JiraProjectKey = null) : ICommand<Project>;

public sealed class CreateProjectHandler(IProjectRepository projects) : ICommandHandler<CreateProjectCommand, Project>
{
    public async ValueTask<Project> Handle(CreateProjectCommand cmd, CancellationToken ct)
    {
        var project = new Project
        {
            Name = cmd.Name,
            Description = cmd.Description,
            JiraProjectKey = cmd.JiraProjectKey,
        };

        return await projects.CreateAsync(project, ct);
    }
}
