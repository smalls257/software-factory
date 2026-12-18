using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Core.Interfaces;

public interface ITaskProjectAssignment
{
    Task AssignProjectAsync(Guid taskId, Guid? projectId, CancellationToken ct = default);
    Task<IReadOnlyList<FactoryTask>> GetHeldByProjectAsync(Guid projectId, CancellationToken ct = default);
}
