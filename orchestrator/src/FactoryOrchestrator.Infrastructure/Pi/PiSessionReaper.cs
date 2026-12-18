using FactoryOrchestrator.Core;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Infrastructure.Pi;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Infrastructure.Pi;

/// <summary>
/// Periodic background service that evicts pi sessions whose LastUsedAt is older
/// than the project's pi_idle_timeout_min. Tick every 30 s — short enough to
/// keep idle pipes from accumulating, long enough not to hammer the DB on settings reads.
/// </summary>
public sealed class PiSessionReaper(
    IPiSessionPool pool,
    IProjectPoolSettingsRepository settings,
    ILogger<PiSessionReaper> logger) : BackgroundService
{
    private static readonly TimeSpan TickInterval = TimeSpan.FromSeconds(30);

    /// <summary>
    /// Exposed for unit tests to drive the reaper tick directly without a timer.
    /// </summary>
    public async Task<int> TickAsync(CancellationToken ct)
    {
        var idleByProject = new Dictionary<Guid, TimeSpan>();
        var now = DateTimeOffset.UtcNow;

        return await pool.EvictWhereAsync(session =>
        {
            if (!idleByProject.TryGetValue(session.ProjectId, out var idle))
            {
                var s = settings.GetAsync(session.ProjectId, ct).GetAwaiter().GetResult();
                idle = s.IdleTimeout;
                idleByProject[session.ProjectId] = idle;
            }
            return now - session.LastUsedAt > idle;
        });
    }

    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        while (!stoppingToken.IsCancellationRequested)
        {
            try
            {
                var evicted = await TickAsync(stoppingToken);
                if (evicted > 0)
                    logger.LogInformation("Reaper evicted {Count} idle pi sessions", evicted);
            }
            catch (Exception ex) when (!ex.IsCancellationOf(stoppingToken))
            {
                logger.LogError(ex, "Reaper tick failed; continuing");
            }
            try { await Task.Delay(TickInterval, stoppingToken); }
            catch (OperationCanceledException) { break; }
        }
    }
}
