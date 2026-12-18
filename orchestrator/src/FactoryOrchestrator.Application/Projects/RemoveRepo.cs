using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Interfaces;
using Mediator;

namespace FactoryOrchestrator.Application.Projects;

public record RemoveRepoCommand(Guid ProjectId, string Repo) : ICommand;

public sealed class RemoveRepoHandler(IProjectRepository projects) : ICommandHandler<RemoveRepoCommand>
{
    public async ValueTask<Unit> Handle(RemoveRepoCommand cmd, CancellationToken ct)
    {
        var projectMaybe = await projects.GetByIdAsync(cmd.ProjectId, ct);
        if (projectMaybe.HasNoValue)
            throw new KeyNotFoundException($"Project {cmd.ProjectId} not found");

        await projects.RemoveRepoAsync(cmd.ProjectId, cmd.Repo, ct);
        return Unit.Value;
    }
}
