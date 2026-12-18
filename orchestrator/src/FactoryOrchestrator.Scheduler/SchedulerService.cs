using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.Extensions.Options;

namespace FactoryOrchestrator.Scheduler;

public class SchedulerService(
    ITaskQueueQuery query,
    ITaskQueue queue,
    ITaskRunStarter runStarter,
    IOptions<SchedulerOptions> options,
    ILogger<SchedulerService> logger) : BackgroundService
{
    // Five retries after the first refusal: the sixth consecutive PinStoreUnavailable fails the task.
    private const int MaxPinStoreAttempts = 5;

    private readonly SchedulerOptions _opts = options.Value;
    private readonly Dictionary<Guid, int> _unavailableAttempts = new();

    protected override async Task ExecuteAsync(CancellationToken ct)
    {
        logger.LogInformation("Scheduler started (max concurrency: {Max})", _opts.MaxConcurrency);

        while (!ct.IsCancellationRequested)
        {
            try { await RunCycleAsync(ct); }
            catch (Exception ex) when (!ex.IsCancellationOf(ct))
            {
                logger.LogError(ex, "Scheduler cycle failed");
            }
            await Task.Delay(TimeSpan.FromSeconds(_opts.PollingIntervalSeconds), ct);
        }
    }

    internal async Task RunCycleAsync(CancellationToken ct)
    {
        foreach (var task in await query.GetQueuedUnblockedAsync(ct))
            if (!await TryStartNextAsync(task, ct))
                break;
    }

    // False stops the cycle on a full cap: every later claim would be denied too.
    private async Task<bool> TryStartNextAsync(FactoryTask task, CancellationToken ct)
    {
        var claimId = Guid.NewGuid();
        var claim = await queue.TryClaimRunSlotAsync(task.Id, claimId, ct);
        if (claim == RunSlotClaim.CapFull) return false;
        if (claim != RunSlotClaim.Claimed) return true;
        // The run records this claim, so only this claim's run can release the task.
        task.ClaimId = claimId;
        await StartOrRollbackAsync(task, ct);
        return true;
    }

    // TryClaimRunSlotAsync already flipped this task to Running before this call -- the claim
    // must be settled for both a refused Result (no Loop, unresolved pin) and a thrown exception.
    private async Task StartOrRollbackAsync(FactoryTask task, CancellationToken ct)
    {
        try { await StartAndReportAsync(task, ct); }
        catch (Exception ex) { logger.LogError(ex, "Failed to start run for task {TaskId}", task.Id); await RollbackClaimAsync(task.Id, "starter threw"); }
    }

    private async Task StartAndReportAsync(FactoryTask task, CancellationToken ct)
    {
        var started = await runStarter.StartAsync(task, ct);
        if (started.IsSuccess)
        {
            _unavailableAttempts.Remove(task.Id);
            logger.LogInformation("Queued run {RunId} for task {TaskId} ({Repo} / {LoopRef})", started.Value, task.Id, task.Repo, task.LoopRef);
        }
        else
            await HandleRefusalAsync(task.Id, started.Error);
    }

    // A refusal that repeats forever must end as a visible Failed task, never as a Queued one that
    // looks like progress. Only an unreachable pin store may retry, and only a bounded number of times.
    private async Task HandleRefusalAsync(Guid taskId, RunStartFailure failure)
    {
        var reason = $"{failure.Error}: {failure.Detail}";
        if (failure.Error != RunStartError.PinStoreUnavailable)
            await FailTaskAsync(taskId, reason);
        else if (CountUnavailableAttempt(taskId) > MaxPinStoreAttempts)
            await FailTaskAsync(taskId, $"gave up after {MaxPinStoreAttempts} retries; last: {reason}");
        else
            await RollbackClaimAsync(taskId, reason);
    }

    // The counter lives in this process: a scheduler restart grants a fresh budget, which only
    // delays a failure for a store that stays down.
    private int CountUnavailableAttempt(Guid taskId) =>
        _unavailableAttempts[taskId] = _unavailableAttempts.GetValueOrDefault(taskId) + 1;

    // Not tied to the cycle's token: a shutdown that interrupted the start must still settle the task.
    private async Task FailTaskAsync(Guid taskId, string reason)
    {
        logger.LogWarning("Run for task {TaskId} can not start ({Reason}) -- failing the task", taskId, reason);
        _unavailableAttempts.Remove(taskId);
        try { await queue.FailUnstartedAsync(taskId, reason, CancellationToken.None); }
        catch (Exception failEx)
        {
            logger.LogError(failEx, "Failing unstartable task {TaskId} failed", taskId);
        }
    }

    // Requeued only for a transient start failure or a thrown starter; the reason is logged here.
    // Not tied to the cycle's token: a shutdown that interrupted the start must still free the slot.
    private async Task RollbackClaimAsync(Guid taskId, string reason)
    {
        logger.LogWarning("Run for task {TaskId} did not start ({Reason}) -- rolling back claim", taskId, reason);
        try { await queue.RequeueAsync(taskId, ct: CancellationToken.None); }
        catch (Exception rollbackEx)
        {
            logger.LogError(rollbackEx, "Requeue rollback failed for task {TaskId}", taskId);
        }
    }
}
