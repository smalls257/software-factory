using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Core.Interfaces;

/// The runs recorded under a task — the one read a Trigger submission needs from the run
/// store, so its tests need not fake all of IRunRepository.
public interface ITaskRunLookup
{
    Task<IReadOnlyList<Run>> ListAsync(Guid? taskId = null, CancellationToken ct = default);
}
