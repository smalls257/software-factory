using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Attachments;

namespace FactoryOrchestrator.Core.Interfaces;

public interface ITriggerRepository
{
    Task<Maybe<Trigger>> GetAsync(Guid id, CancellationToken ct = default);
    Task<IReadOnlyList<Trigger>> ListForProjectAsync(Guid projectId, CancellationToken ct = default);
    Task<IReadOnlyList<Trigger>> ListByEventKindAsync(string eventKind, CancellationToken ct = default);
    /// False when the project already has a Trigger with this name.
    Task<bool> TryInsertAsync(Trigger trigger, CancellationToken ct = default);
    /// Writes updated's configuration only, never state (pause and PATCH must not undo each
    /// other), and only while the stored configuration still equals expected's -- the read the
    /// update was built from. False when it no longer does (a concurrent PATCH, or deleted):
    /// writing anyway would silently revert the other writer's fields.
    Task<bool> UpdateAsync(Trigger expected, Trigger updated, CancellationToken ct = default);
    Task SetStateAsync(Guid id, TriggerState state, CancellationToken ct = default);
    Task DeleteAsync(Guid id, CancellationToken ct = default);
}
