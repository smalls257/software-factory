using System.Collections.Concurrent;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Infrastructure.Pi;

/// <summary>
/// Caches one PiSession per (project, role). Capacity is per-project from
/// IProjectPoolSettingsRepository; at-cap eviction policy is LRU by LastUsedAt.
/// Idle eviction is handled by PiSessionReaper (a background service), not here.
/// </summary>
public sealed class PiSessionPool(
    IPiProcessLauncher launcher,
    IProjectPoolSettingsRepository settings,
    ILoggerFactory loggerFactory) : IPiSessionPool
{
    private readonly ConcurrentDictionary<(Guid ProjectId, string Role), PiSession> _sessions = new();
    private readonly SemaphoreSlim _capGate = new(1, 1);
    private readonly ILogger<PiSessionPool> _logger = loggerFactory.CreateLogger<PiSessionPool>();
    private readonly ILogger<PiSession> _sessionLogger = loggerFactory.CreateLogger<PiSession>();

    public async Task<PiSession> GetOrCreateAsync(
        Guid projectId, string role, PiLaunchRequest request, CancellationToken ct)
    {
        var key = (projectId, role);
        if (_sessions.TryGetValue(key, out var existing) && existing.IsUsable)
            return existing;

        await _capGate.WaitAsync(ct);
        try { return await LaunchAndPoolAsync(projectId, role, key, request, ct); }
        finally { _capGate.Release(); }
    }

    private async Task<PiSession> LaunchAndPoolAsync(
        Guid projectId, string role, (Guid, string) key, PiLaunchRequest request, CancellationToken ct)
    {
        if (_sessions.TryGetValue(key, out var existing) && existing.IsUsable)
            return existing;
        if (existing is not null && _sessions.TryRemove(key, out var dead))
            await dead.DisposeAsync();

        var cfg = await settings.GetAsync(projectId, ct);
        await EnforceCapAsync(projectId, cfg.PoolCap);

        var session = await PiSession.StartAsync(launcher, request, _sessionLogger, ct);
        _sessions[key] = session;
        _logger.LogInformation("Pooled new session project={ProjectId} role={Role} count={Count}",
            projectId, role, _sessions.Count);
        return session;
    }

    public async Task<int> EvictWhereAsync(Func<PiSession, bool> predicate)
    {
        // Snapshot the keys before evicting. Sessions added after this snapshot are not
        // evicted in this call — intentional best-effort semantics for the reaper use case.
        var doomed = _sessions
            .Where(kv => predicate(kv.Value))
            .Select(kv => kv.Key)
            .ToList();

        var evicted = 0;
        foreach (var key in doomed)
        {
            if (_sessions.TryRemove(key, out var session))
            {
                await session.DisposeAsync();
                evicted++;
            }
        }
        return evicted;
    }

    private async Task EnforceCapAsync(Guid projectId, int cap)
    {
        while (_sessions.Count(kv => kv.Key.ProjectId == projectId) >= cap)
        {
            var lru = _sessions
                .Where(kv => kv.Key.ProjectId == projectId)
                .MinBy(kv => kv.Value.LastUsedAt);

            // MinBy returns default when the LINQ source is empty — possible if a concurrent
            // EvictWhereAsync removed sessions between the while-check and the LINQ query.
            if (lru.Key == default) break;
            if (_sessions.TryRemove(lru.Key, out var evicted))
            {
                await evicted.DisposeAsync();
                _logger.LogInformation("Evicted LRU session project={ProjectId} role={Role}",
                    lru.Key.ProjectId, lru.Key.Role);
            }
        }
    }

    public async ValueTask DisposeAsync()
    {
        foreach (var session in _sessions.Values)
            await session.DisposeAsync();
        _sessions.Clear();
        _capGate.Dispose();
    }
}
