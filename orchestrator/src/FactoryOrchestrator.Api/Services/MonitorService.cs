using FactoryOrchestrator.Application.Attachments;
using FactoryOrchestrator.Application.Worker;
using FactoryOrchestrator.Core;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.Extensions.Options;

namespace FactoryOrchestrator.Api.Services;

public class MonitorOptions
{
    public int LeaseRecoveryIntervalSeconds { get; set; } = 15;
    public int GateCheckIntervalSeconds { get; set; } = 60;
    public int OrphanedTaskTimeoutMinutes { get; set; } = 60;
}

/// <summary>
/// The walker's clock. Every tick (15 s) it recovers cycles whose worker went silent and
/// re-drives Trigger firings that were admitted but never started; every fourth tick (60 s) it
/// approves gates whose PR merged; and it releases Running tasks that never got a run. Each
/// pass runs and fails on its own, so one failure never hides the others.
/// </summary>
public class MonitorService(
    IServiceScopeFactory scopes,
    ITaskQueue queue,
    IOptions<MonitorOptions> options,
    ILogger<MonitorService> logger) : BackgroundService
{
    private readonly MonitorOptions _opts = options.Value;
    private long _tick;

    protected override async Task ExecuteAsync(CancellationToken ct)
    {
        logger.LogInformation(
            "Monitor started (lease recovery every {Lease}s, gate check every {Gate}s)",
            _opts.LeaseRecoveryIntervalSeconds, _opts.GateCheckIntervalSeconds);
        while (!ct.IsCancellationRequested)
        {
            await CheckAsync(ct);
            await Task.Delay(TimeSpan.FromSeconds(_opts.LeaseRecoveryIntervalSeconds), ct);
        }
    }

    internal async Task CheckAsync(CancellationToken ct)
    {
        var tick = _tick++;
        await using var scope = scopes.CreateAsyncScope();
        var services = scope.ServiceProvider;
        await RunPassAsync("lease recovery", () => services.GetRequiredService<RecoverExpiredCycleLeasesHandler>().HandleAsync(ct), ct);
        await RunPassAsync("unstarted-firing sweep", () => services.GetRequiredService<ResumeUnstartedFiringsHandler>().HandleAsync(ct), ct);
        if (tick % GateCheckEveryTicks == 0)
            await RunPassAsync("merged-gate check", () => services.GetRequiredService<ApproveMergedGatesHandler>().HandleAsync(ct), ct);
        if (tick % OrphanSweepEveryTicks == 0)
            await RunPassAsync("orphaned-task release", () => ReleaseOrphanedRunningTasksAsync(ct), ct);
    }

    private long GateCheckEveryTicks => Math.Max(1, _opts.GateCheckIntervalSeconds / Math.Max(1, _opts.LeaseRecoveryIntervalSeconds));

    // The orphan sweep is judged in minutes, so once a minute is far finer than it needs.
    private long OrphanSweepEveryTicks => GateCheckEveryTicks;

    private async Task RunPassAsync(string pass, Func<Task> run, CancellationToken ct)
    {
        try
        {
            await run();
        }
        catch (Exception ex) when (!ex.IsCancellationOf(ct))
        {
            logger.LogError(ex, "Monitor: the {Pass} failed this cycle; it runs again next cycle", pass);
        }
    }

    // A Running task with no open run holds a scheduler concurrency slot forever (the cap counts
    // Running tasks): the scheduler died between claiming it and writing its run.
    private async Task ReleaseOrphanedRunningTasksAsync(CancellationToken ct)
    {
        var timeout = TimeSpan.FromMinutes(_opts.OrphanedTaskTimeoutMinutes);
        foreach (var taskId in await queue.ReleaseOrphanedRunningTasksAsync(timeout, ct))
            logger.LogWarning("Released task {TaskId} as Failed: Running for over {Timeout} with no open run", taskId, timeout);
    }
}
