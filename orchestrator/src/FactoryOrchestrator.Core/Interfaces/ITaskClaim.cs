using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Core.Interfaces;

/// Creates a task under the id the caller chose, at most once. The id is the idempotency key
/// for a caller that must not create the same task twice across retries (a Trigger firing's
/// submission); ITaskRepository.CreateAsync mints its own id and cannot serve that.
public interface ITaskClaim
{
    /// False when a task with this id already exists; nothing is written then.
    Task<bool> TryCreateAsync(FactoryTask task, CancellationToken ct = default);
}
