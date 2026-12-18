using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;

namespace FactoryOrchestrator.Application.Projects;

public record UpdateGoalCommand(Guid ProjectId, Guid GoalId, GoalStatus Status) : ICommand;

public sealed class UpdateGoalHandler(IProjectRepository projects) : ICommandHandler<UpdateGoalCommand>
{
    public async ValueTask<Unit> Handle(UpdateGoalCommand cmd, CancellationToken ct)
    {
        var projectMaybe = await projects.GetByIdAsync(cmd.ProjectId, ct);
        if (projectMaybe.HasNoValue)
            throw new KeyNotFoundException($"Project {cmd.ProjectId} not found");
        var project = projectMaybe.Value;

        var goal = project.Goals.FirstOrDefault(g => g.Id == cmd.GoalId)
            ?? throw new KeyNotFoundException($"Goal {cmd.GoalId} not found");

        goal.Status = cmd.Status;
        goal.CompletedAt = cmd.Status == GoalStatus.Active ? null : DateTime.UtcNow;
        await projects.UpdateGoalAsync(goal, ct);
        return Unit.Value;
    }
}
