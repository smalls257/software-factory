namespace FactoryOrchestrator.Core.Interfaces;

public interface ITaskLookup
{
    Task UpdateDescriptionAsync(Guid id, string? title, string? description, CancellationToken ct = default);
}
