using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Core.Interfaces;

public interface ITaskDependencyGraph
{
    Task AddDependenciesAsync(Guid taskId, IReadOnlyList<Guid> dependsOn, CancellationToken ct = default);
    Task<int> RemoveDependencyAsync(Guid taskId, Guid dependsOnId, CancellationToken ct = default);
    Task<Dictionary<Guid, int>> GetUnmetDependencyCountsAsync(IEnumerable<Guid> taskIds, CancellationToken ct = default);
    Task<IReadOnlyList<FactoryTask>> GetDependenciesAsync(Guid taskId, CancellationToken ct = default);
}
