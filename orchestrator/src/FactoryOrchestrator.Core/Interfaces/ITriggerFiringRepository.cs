using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Attachments;

namespace FactoryOrchestrator.Core.Interfaces;

public interface ITriggerFiringRepository
{
    Task<FiringInsert> TryInsertAsync(NewFiring firing, CancellationToken ct = default);
    Task RecordOutcomeAsync(FiringOutcomeRecord record, CancellationToken ct = default);
    Task<Maybe<TriggerFiring>> GetAsync(Guid id, CancellationToken ct = default);
    Task<IReadOnlyList<TriggerFiring>> ListForTriggerAsync(Guid triggerId, int limit, CancellationToken ct = default);
    /// True while a firing is pending, coalesced or awaiting approval, or a started run is not terminal.
    Task<bool> HasUnfinishedWorkAsync(Guid triggerId, CancellationToken ct = default);
}
