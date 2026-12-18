using FactoryOrchestrator.Core.Execution;

namespace FactoryOrchestrator.Core.Interfaces;

/// <summary>Reads back an already-cut pin; never cuts a new one, so a run cannot drift off its closure.</summary>
public interface IPinSource
{
    Task<PinSnapshot> FetchAsync(Guid pinId, CancellationToken ct = default);
}
