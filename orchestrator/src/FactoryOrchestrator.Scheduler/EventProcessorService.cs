using System.Text.Json;
using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Events;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure.Events.Hubs;
using Microsoft.AspNetCore.SignalR;

namespace FactoryOrchestrator.Scheduler;

/// <summary>
/// Consumes run-events from the event bus and updates Postgres state.
/// This is how the orchestrator learns about what runs are doing.
/// </summary>
public class EventProcessorService(
    IEventBus eventBus,
    IRunRepository runs,
    ITaskRepository tasks,
    ITaskQueue queue,
    IActivityLogger activityLogger,
    IHubContext<ProjectHub> projectHub,
    ILogger<EventProcessorService> logger) : BackgroundService
{
    private const int MaxProcessAttempts = 3;
    private const int PendingLogEveryNEvents = 50;
    private int _eventsSincePendingLog;

    protected override async Task ExecuteAsync(CancellationToken ct)
    {
        logger.LogInformation("Event processor started");

        await foreach (var msg in eventBus.SubscribeAsync(
            Streams.RunEvents, "orchestrator", "processor-1", ct))
        {
            await HandleWithRetryBudgetAsync(msg, ct);
            await LogPendingDepthPeriodicallyAsync(ct);
        }
    }

    private async Task LogPendingDepthPeriodicallyAsync(CancellationToken ct)
    {
        if (++_eventsSincePendingLog < PendingLogEveryNEvents) return;
        _eventsSincePendingLog = 0;
        var pending = await eventBus.PendingCountAsync(Streams.RunEvents, "orchestrator", ct);
        logger.LogInformation("Run-events consumer PEL depth: {Pending}", pending);
    }

    public async Task HandleWithRetryBudgetAsync(EventMessage msg, CancellationToken ct)
    {
        // The retry assumes ProcessEventAsync is idempotent on a partial-then-throw: an
        // attempt that mutated some state before failing must be safe to re-run. If you add
        // a non-idempotent side effect here, guard it or the budget will double-apply it.
        for (var attempt = 1; attempt <= MaxProcessAttempts; attempt++)
        {
            try
            {
                await ProcessEventAsync(msg.Event, ct);
                await eventBus.AckAsync(Streams.RunEvents, "orchestrator", msg.Id, ct);
                return;
            }
            catch (Exception ex) when (attempt < MaxProcessAttempts)
            {
                logger.LogWarning(ex, "Event {EventId} ({Type}) attempt {Attempt}/{Max} failed; retrying",
                    msg.Id, msg.Event.Type, attempt, MaxProcessAttempts);
            }
            catch (Exception ex)
            {
                // Budget exhausted. Do NOT leave it in the PEL to burn a cap slot forever —
                // dead-letter (visible) then ack so the stream drains (#5).
                await eventBus.DeadLetterAsync(Streams.RunEvents, msg.Event,
                    $"failed after {MaxProcessAttempts} attempts: {ex.Message}", ct);
                await eventBus.AckAsync(Streams.RunEvents, "orchestrator", msg.Id, ct);
                return;
            }
        }
    }

    public async Task ProcessEventAsync(FactoryEvent evt, CancellationToken ct)
    {
        if (!Guid.TryParse(evt.RunId, out var runId))
        {
            // Acked and dropped by the caller. Logged because a malformed id is a
            // producer bug, and a producer bug that leaves no trace is indistinguishable
            // from an event that was handled.
            logger.LogWarning("Dropping event {Type}: run id {RunId} is not a GUID", evt.Type, evt.RunId);
            return;
        }

        switch (evt.Type)
        {
            case EventTypes.RunStarted:
                await HandleRunStartedAsync(runId, ct);
                break;

            case EventTypes.RunCompleted:
                await HandleRunCompletedAsync(runId, evt.Payload, ct);
                break;

            case EventTypes.RunFailed:
                await HandleRunFailedAsync(runId, evt.Payload, ct);
                break;

            default:
                // Acked and dropped by the caller, deliberately: throwing here would
                // burn the retry budget and dead-letter every event type published by
                // newer code. Information, not Debug — a silently dropped event looks
                // exactly like a processed one.
                logger.LogInformation("No handler for event type {Type}; acked and dropped", evt.Type);
                break;
        }
    }

    private async Task HandleRunStartedAsync(Guid runId, CancellationToken ct)
    {
        logger.LogInformation("Run {RunId} started", runId);
        var runMaybe = await runs.GetByIdAsync(runId, ct);
        if (runMaybe.HasNoValue) return;
        var run = runMaybe.Value;
        var taskMaybe = await tasks.GetByIdAsync(run.TaskId, ct);
        if (taskMaybe.HasValue && taskMaybe.Value.ProjectId is { } projectId)
            await EmitActivityAsync(projectId, "info", null,
                $"Task '{taskMaybe.Value.Title}' started running", ct);
    }

    private async Task HandleRunCompletedAsync(Guid runId, JsonDocument payload, CancellationToken ct)
    {
        var runMaybe = await runs.GetByIdAsync(runId, ct);
        if (runMaybe.HasNoValue) return;
        var run = runMaybe.Value;

        // Extract prUrl from camelCase or snake_case payloads.
        string? prUrl = null;
        if (payload.RootElement.TryGetProperty("prUrl", out var prop) ||
            payload.RootElement.TryGetProperty("pr_url", out prop))
            prUrl = prop.GetString();

        if (prUrl is not null)
            await runs.SetPrUrlAsync(runId, prUrl, ct);

        var taskMaybe = await tasks.GetByIdAsync(run.TaskId, ct);
        if (taskMaybe.HasValue)
        {
            var task = taskMaybe.Value;
            await ReleaseUnderRunClaimAsync(run, FactoryTaskStatus.Completed, ct);

            // Emit SignalR for Running tasks and already-Completed tasks
            // (cycle completion sets Completed in DB before publishing the event).
            // Skip Cancelled/Failed/other terminal states — they should not flip to Completed.
            if (task.ProjectId.HasValue &&
                task.Status is FactoryTaskStatus.Running or FactoryTaskStatus.Completed)
            {
                var msg = prUrl is not null
                    ? $"Task '{task.Title}' completed — PR: {prUrl}"
                    : $"Task '{task.Title}' completed";
                await EmitActivityAsync(task.ProjectId.Value, "success", null, msg, ct);
            }
        }

        logger.LogInformation("Run {RunId} completed, PR: {PrUrl}", runId, prUrl ?? "none");
    }

    // Through the run, not the task id: a run event can arrive after the task was requeued and
    // claimed again, and the new attempt is not this run's to end. Usually the run's own
    // activity has already released the task (Information); still Running under another claim
    // is a slot this run cannot free (Warning) -- unless a rewind of this run holds it, as every
    // rewound run's end finds (Information).
    private async Task ReleaseUnderRunClaimAsync(Run run, FactoryTaskStatus terminal, CancellationToken ct)
    {
        var release = await queue.ReleaseRunTaskAsync(run.Id, terminal, ct);
        if (release.Released)
            return;
        logger.Log(release.WarrantsWarning ? LogLevel.Warning : LogLevel.Information,
            "Run {RunId} event {Terminal} did not release task {TaskId}: the task is {TaskStatus} under claim {TaskClaimId}, the run was started under claim {RunClaimId}",
            run.Id, terminal, run.TaskId, release.TaskStatus, release.TaskClaimId, release.RunClaimId);
    }

    private async Task HandleRunFailedAsync(Guid runId, JsonDocument payload, CancellationToken ct)
    {
        var runMaybe = await runs.GetByIdAsync(runId, ct);
        if (runMaybe.HasNoValue) return;
        var run = runMaybe.Value;

        string? error = null;
        if (payload.RootElement.TryGetProperty("error", out var prop))
            error = prop.GetString();

        var taskMaybe = await tasks.GetByIdAsync(run.TaskId, ct);
        if (taskMaybe.HasValue)
        {
            var task = taskMaybe.Value;
            await ReleaseUnderRunClaimAsync(run, FactoryTaskStatus.Failed, ct);

            // Emit SignalR for Running tasks and already-Failed tasks
            // (cycle completion sets Failed in DB before publishing the event).
            // Skip Cancelled/other terminal states.
            if (task.ProjectId.HasValue &&
                task.Status is FactoryTaskStatus.Running or FactoryTaskStatus.Failed)
            {
                var errMsg = error is not null
                    ? $"Task '{task.Title}' failed: {error[..Math.Min(200, error.Length)]}"
                    : $"Task '{task.Title}' failed";
                await EmitActivityAsync(task.ProjectId.Value, "error", null, errMsg, ct);
            }
        }

        logger.LogWarning("Run {RunId} failed: {Error}", runId, error ?? "unknown");
    }

    private async Task EmitActivityAsync(
        Guid projectId, string level, string? agentRole, string message, CancellationToken ct)
    {
        try { await activityLogger.LogAsync(projectId, level, agentRole, message, ct); }
        catch (Exception ex) { logger.LogDebug(ex, "Failed to persist activity for project {Id}", projectId); }

        try
        {
            await projectHub.Clients
                .Group($"project:{projectId}")
                .SendAsync("ProjectActivity", new
                {
                    projectId = projectId.ToString(),
                    level,
                    agentRole,
                    message,
                    timestamp = DateTime.UtcNow,
                }, ct);
        }
        catch (Exception ex) { logger.LogDebug(ex, "Failed to broadcast activity for project {Id}", projectId); }
    }
}
