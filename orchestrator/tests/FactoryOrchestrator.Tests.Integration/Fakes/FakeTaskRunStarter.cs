using System.Collections.Concurrent;
using System.Text.Json;
using CSharpFunctionalExtensions;
using Dapper;
using FactoryOrchestrator.Core.Events;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Npgsql;

namespace FactoryOrchestrator.Tests.Integration.Fakes;

/// <summary>
/// Replaces ITaskRunStarter in integration tests. Writes the queued run + cycle 0 via IRunControl,
/// transitions the run + cycle to terminal state in Postgres after DelayMs, and publishes synthetic
/// completion/failure events on the event bus so EventProcessorService releases the task and notifies triggers.
/// </summary>
public class FakeTaskRunStarter(
    IRunControl runControl,
    NpgsqlDataSource dataSource,
    IEventBus eventBus) : ITaskRunStarter
{
    private readonly ConcurrentQueue<RunBehavior> _behaviors = new();

    public void Enqueue(RunBehavior? behavior = null) =>
        _behaviors.Enqueue(behavior ?? new RunBehavior());

    public void ClearBehaviors() { while (_behaviors.TryDequeue(out _)) { } }

    public async Task<Result<Guid, RunStartFailure>> StartAsync(FactoryTask task, CancellationToken ct = default)
    {
        if (string.IsNullOrWhiteSpace(task.LoopRef))
            return Result.Failure<Guid, RunStartFailure>(new(RunStartError.NoLoopRef, "task has no loop ref"));

        var runId = Guid.NewGuid();
        var pinId = Guid.NewGuid();
        await runControl.StartQueuedRunAsync(
            new NewQueuedRun(runId, task.Id, task.ClaimId, pinId, "sha256:fake"), ct);

        var behavior = _behaviors.TryDequeue(out var b) ? b : new RunBehavior();
        ScheduleSyntheticCompletion(runId, task.Id, behavior);
        return Result.Success<Guid, RunStartFailure>(runId);
    }

    private void ScheduleSyntheticCompletion(Guid runId, Guid taskId, RunBehavior behavior)
    {
        if (behavior.NeverComplete) return;
        _ = Task.Run(async () =>
        {
            await Task.Delay(behavior.DelayMs, CancellationToken.None);
            await MarkRunAndCycleEndedAsync(runId, behavior);
            var (eventType, payload) = behavior.ShouldFail
                ? (EventTypes.RunFailed, JsonSerializer.Serialize(new
                {
                    run_id = runId,
                    task_id = taskId,
                    error = behavior.Error ?? "simulated failure",
                }))
                : (EventTypes.RunCompleted, JsonSerializer.Serialize(new
                {
                    run_id = runId,
                    task_id = taskId,
                    pr_url = behavior.PrUrl,
                }));
            await eventBus.PublishAsync(
                Streams.RunEvents,
                new FactoryEvent(eventType, runId.ToString(), JsonDocument.Parse(payload), DateTime.UtcNow));
        }, CancellationToken.None);
    }

    private async Task MarkRunAndCycleEndedAsync(Guid runId, RunBehavior behavior)
    {
        var runStatus = RunStatusWire.ToWire(behavior.ShouldFail ? RunStatus.Failed : RunStatus.Completed);
        var cycleStatus = behavior.ShouldFail ? "failed" : "ok";
        var reason = behavior.ShouldFail ? "cycle_failed" : "max_cycles_reached";
        var error = behavior.ShouldFail ? (behavior.Error ?? "simulated failure") : null;
        var prUrl = behavior.ShouldFail ? null : behavior.PrUrl;
        await using var conn = await dataSource.OpenConnectionAsync(CancellationToken.None);
        await conn.ExecuteAsync(
            """
            UPDATE run_cycles
               SET status = @cycleStatus,
                   termination_reason = @reason,
                   error = @error,
                   completed_at = now()
             WHERE run_id = @runId AND cycle_number = 0 AND completed_at IS NULL;
            UPDATE runs
               SET status = @runStatus,
                   completed_at = now(),
                   pr_url = COALESCE(@prUrl, pr_url),
                   error = COALESCE(@error, error),
                   termination_reason = @reason
             WHERE id = @runId AND status NOT IN ('completed', 'failed', 'cancelled');
            """,
            new { runId, runStatus, cycleStatus, reason, error, prUrl });
    }
}

public record RunBehavior(
    bool ShouldFail = false,
    string PrUrl = "https://github.com/test/repo/pull/1",
    string? Error = null,
    int DelayMs = 150,
    bool NeverComplete = false);
