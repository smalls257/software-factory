using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Core.Interfaces;

public interface ITaskQueueQuery
{
    Task<IReadOnlyList<FactoryTask>> GetQueuedUnblockedAsync(CancellationToken ct = default);
    Task<int> GetQueuedCountAsync(CancellationToken ct = default);
}
