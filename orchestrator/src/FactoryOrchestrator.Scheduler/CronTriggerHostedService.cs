using FactoryOrchestrator.Application.Attachments;
using FactoryOrchestrator.Core;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Scheduler;

/// <summary>
/// Evaluates active cron triggers on a 30-second cadence inside the Scheduler process.
/// Keeps recurring schedules alive across API restarts without double-firing per UTC minute.
/// </summary>
public sealed class CronTriggerHostedService(
    IServiceScopeFactory scopes,
    ILogger<CronTriggerHostedService> logger) : BackgroundService
{
    internal static readonly TimeSpan PollInterval = TimeSpan.FromSeconds(30);

    protected override async Task ExecuteAsync(CancellationToken ct)
    {
        logger.LogInformation("CronTriggerHostedService started (interval: {IntervalSeconds}s)", PollInterval.TotalSeconds);
        while (!ct.IsCancellationRequested)
        {
            try
            {
                await RunTickAsync(DateTime.UtcNow, ct);
            }
            catch (Exception ex) when (!ex.IsCancellationOf(ct))
            {
                logger.LogError(ex, "Cron trigger evaluation tick failed");
            }
            await Task.Delay(PollInterval, ct);
        }
    }

    internal async Task<int> RunTickAsync(DateTime utcNow, CancellationToken ct)
    {
        await using var scope = scopes.CreateAsyncScope();
        var evaluator = scope.ServiceProvider.GetRequiredService<ICronTriggerEvaluator>();
        var fired = await evaluator.EvaluateDueAsync(utcNow, ct);
        if (fired > 0)
            logger.LogInformation("Cron evaluation tick fired {Count} trigger(s) at {UtcNow:O}", fired, utcNow);
        return fired;
    }
}
