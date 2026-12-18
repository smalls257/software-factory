using System.Text.Json;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.Extensions.Caching.Memory;

namespace FactoryOrchestrator.Infrastructure.Composition;

/// <summary>
/// Reads an already-cut pin back through the pin client. A pin is immutable by construction
/// (content-hashed), so it is cached for the life of the process: a worker claiming a cycle
/// never waits on context-service for a closure the orchestrator has already seen.
/// </summary>
public sealed class HttpPinSource(IPinClient pinClient, IMemoryCache cache) : IPinSource
{
    private static readonly TimeSpan Retention = TimeSpan.FromHours(6);

    public async Task<PinSnapshot> FetchAsync(Guid pinId, CancellationToken ct = default)
    {
        if (cache.TryGetValue(CacheKey(pinId), out PinSnapshot? cached) && cached is not null)
            return cached;
        var pin = await pinClient.GetPinAsync(pinId, ct);
        var snapshot = new PinSnapshot(pin.Id, pin.ContentHash, JsonSerializer.Serialize(pin), JsonSerializer.Serialize(pin.Closure));
        cache.Set(CacheKey(pinId), snapshot, Retention);
        return snapshot;
    }

    private static string CacheKey(Guid pinId) => $"pin-snapshot:{pinId}";
}
