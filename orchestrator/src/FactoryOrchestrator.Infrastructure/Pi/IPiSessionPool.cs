using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Infrastructure.Pi;

public interface IPiSessionPool : IAsyncDisposable
{
    Task<PiSession> GetOrCreateAsync(
        Guid projectId, string role, PiLaunchRequest request, CancellationToken ct);

    /// <summary>Evict every session matching the predicate. Returns count evicted.</summary>
    Task<int> EvictWhereAsync(Func<PiSession, bool> predicate);
}
