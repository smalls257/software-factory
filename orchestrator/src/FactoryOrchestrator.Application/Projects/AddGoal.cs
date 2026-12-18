using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;

namespace FactoryOrchestrator.Application.Projects;

public record AddGoalCommand(Guid ProjectId, string Description) : ICommand<ProjectGoal>;

public sealed class AddGoalHandler(IProjectRepository projects) : ICommandHandler<AddGoalCommand, ProjectGoal>
{
    public async ValueTask<ProjectGoal> Handle(AddGoalCommand cmd, CancellationToken ct)
    {
        var projectMaybe = await projects.GetByIdAsync(cmd.ProjectId, ct);
        if (projectMaybe.HasNoValue)
            throw new KeyNotFoundException($"Project {cmd.ProjectId} not found");

        return await projects.AddGoalAsync(new ProjectGoal
        {
            ProjectId = cmd.ProjectId,
            Description = cmd.Description,
        }, ct);
    }
}
