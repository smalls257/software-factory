using FactoryOrchestrator.Core.Interfaces;
using Mediator;

namespace FactoryOrchestrator.Application.Projects;

public record DeleteProjectCommand(Guid ProjectId) : ICommand;

public sealed class DeleteProjectHandler(IProjectRepository projects) : ICommandHandler<DeleteProjectCommand>
{
    public async ValueTask<Unit> Handle(DeleteProjectCommand cmd, CancellationToken ct)
    {
        await projects.DeleteAsync(cmd.ProjectId, ct);
        return Unit.Value;
    }
}
