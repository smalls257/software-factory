using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Interfaces;
using Mediator;

namespace FactoryOrchestrator.Application.Tasks;

public record UpdateTaskCommand(Guid Id, string? Title, string? Description) : ICommand;

public sealed class UpdateTaskHandler(ITaskRepository tasks, ITaskLookup taskLookup) : ICommandHandler<UpdateTaskCommand>
{
    public async ValueTask<Unit> Handle(UpdateTaskCommand command, CancellationToken ct)
    {
        var taskMaybe = await tasks.GetByIdAsync(command.Id, ct);
        if (taskMaybe.HasNoValue)
            throw new KeyNotFoundException($"Task {command.Id} not found");
        var task = taskMaybe.Value;

        await taskLookup.UpdateDescriptionAsync(task.Id, command.Title, command.Description, ct);
        return Unit.Value;
    }
}
