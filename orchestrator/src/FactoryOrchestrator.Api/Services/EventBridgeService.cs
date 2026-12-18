using System.Text.Json;
using CSharpFunctionalExtensions;
using FactoryOrchestrator.Api.Hubs;
using FactoryOrchestrator.Core.Events;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.AspNetCore.SignalR;

namespace FactoryOrchestrator.Api.Services;

/// <summary>
/// Bridges the internal event bus to SignalR so browser clients receive
/// real-time run, node, and activity updates without polling.
///
/// Subscribes to run-events, node-events, and activity streams and pushes:
///   RunStatusChanged  → all-clients broadcast + task:{taskId} group + run:{runId} group
///   NodeStatusChanged → run:{runId} group
///   ActivityEvent     → all-clients broadcast + task:{taskId} group + run:{runId} group
/// </summary>
public class EventBridgeService(
    IEventBus eventBus,
    IRunRepository runs,
    IAttentionRepository attention,
    IQualityRepository qualityRepo,
    IHubContext<RunHub> hub,
    ILogger<EventBridgeService> logger) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken ct)
    {
        logger.LogInformation("EventBridge started");

        var runTask      = ConsumeStreamAsync(Streams.RunEvents,      "signalr-bridge", "bridge-run",      ct);
        var nodeTask     = ConsumeStreamAsync(Streams.NodeEvents,     "signalr-bridge", "bridge-node",     ct);
        var activityTask = ConsumeStreamAsync(Streams.ActivityEvents, "signalr-bridge", "bridge-activity", ct);
        await Task.WhenAll(runTask, nodeTask, activityTask);
    }

    private async Task ConsumeStreamAsync(
        string stream, string group, string consumer, CancellationToken ct)
    {
        await foreach (var msg in eventBus.SubscribeAsync(stream, group, consumer, ct))
        {
            try
            {
                logger.LogDebug("EventBridge: received {EventType} for run {RunId}", msg.Event.Type, msg.Event.RunId);
                await DispatchAsync(msg.Event, ct);
                await eventBus.AckAsync(stream, group, msg.Id, ct);
            }
            catch (Exception ex)
            {
                logger.LogError(ex, "EventBridge failed on {Type} ({Stream})", msg.Event.Type, stream);
            }
        }
    }

    private static readonly HashSet<string> RunStatusEvents =
        [EventTypes.RunStarted, EventTypes.RunCompleted, EventTypes.RunFailed];

    private static readonly HashSet<string> NodeStatusEvents =
        [EventTypes.NodeStarted, EventTypes.NodeCompleted, EventTypes.NodeFailed];

    private static readonly HashSet<string> ActivityEvents =
    [
        EventTypes.ActivityNodeStarted, EventTypes.ActivityNodeCompleted, EventTypes.ActivityNodeFailed,
        EventTypes.ActivityGateWaiting, EventTypes.ActivityGateApproved,
        EventTypes.ActivityQualityPassed, EventTypes.ActivityQualityFailed, EventTypes.ActivityQualityEscalated,
        EventTypes.ActivityPrCreated, EventTypes.ActivityReviewRequested, EventTypes.ActivityRevisionRequested,
    ];

    private Task DispatchAsync(FactoryEvent evt, CancellationToken ct)
    {
        if (RunStatusEvents.Contains(evt.Type)) return PushRunStatusAsync(evt, ct);
        if (evt.Type == EventTypes.RunGateWaiting) return PushGateWaitingAsync(evt, ct);
        if (NodeStatusEvents.Contains(evt.Type)) return PushNodeStatusAsync(evt);
        return ActivityEvents.Contains(evt.Type) ? PushActivityAsync(evt, ct) : Task.CompletedTask;
    }

    private async Task PushRunStatusAsync(FactoryEvent evt, CancellationToken ct)
    {
        if (!Guid.TryParse(evt.RunId, out var runId)) return;

        // Fetch run for taskId + current state (may be slightly ahead of the event)
        var runMaybe = await runs.GetByIdAsync(runId, ct);

        string? prUrl = null, error = null, taskId = null;
        if (runMaybe.HasValue)
        {
            prUrl = runMaybe.Value.PrUrl;
            error = runMaybe.Value.Error;
            taskId = runMaybe.Value.TaskId.ToString();
        }

        // Also pull from payload as fallback (run may not be persisted yet on run.started)
        if (evt.Payload.RootElement.TryGetProperty("pr_url", out var p)) prUrl ??= p.GetString();
        if (evt.Payload.RootElement.TryGetProperty("error", out var e)) error ??= e.GetString();
        if (evt.Payload.RootElement.TryGetProperty("task_id", out var t)) taskId ??= t.GetString();

        var payload = new
        {
            runId = evt.RunId,
            taskId,
            status = evt.Type,
            prUrl,
            error,
        };

        // Broadcast to everyone, and to scoped groups
        await hub.Clients.All.SendAsync("RunStatusChanged", payload, ct);

        if (taskId is not null)
            await hub.Clients.Group($"task:{taskId}").SendAsync("RunStatusChanged", payload, ct);

        await hub.Clients.Group($"run:{evt.RunId}").SendAsync("RunStatusChanged", payload, ct);

        logger.LogDebug("RunStatusChanged pushed for run {RunId} ({Type})", evt.RunId, evt.Type);
    }

    private async Task PushGateWaitingAsync(FactoryEvent evt, CancellationToken ct)
    {
        string? taskId = null;
        if (evt.Payload.RootElement.TryGetProperty("task_id", out var t)) taskId = t.GetString();

        logger.LogInformation("EventBridge: broadcasting GateWaiting for run {RunId}, task {TaskId}", evt.RunId, taskId);
        var payload = new { runId = evt.RunId, taskId };
        await hub.Clients.All.SendAsync("GateWaiting", payload, ct);
        logger.LogDebug("GateWaiting pushed for run {RunId}", evt.RunId);

        // Persist so the gate bell can query pending gates on page load/reconnect.
        if (Guid.TryParse(evt.RunId, out var runGuid) && Guid.TryParse(taskId, out var taskGuid))
        {
            try
            {
                await attention.CreateAsync(new AttentionItem
                {
                    Id = Guid.NewGuid(),
                    RunId = runGuid,
                    TaskId = taskGuid,
                    Node = "wait_for_approval",
                    EventType = "gate_waiting",
                    Message = $"Run {evt.RunId[..8]} is waiting for approval",
                    CreatedAt = DateTime.UtcNow,
                }, ct);
            }
            catch (Exception ex)
            {
                logger.LogError(ex, "Failed to persist gate_waiting attention item for run {RunId}", evt.RunId);
            }
        }
    }



    private async Task PushNodeStatusAsync(FactoryEvent evt)
    {
        string? node = null, nextNode = null, edgeCondition = null, edgeStyle = null;
        int? attempt = null;
        if (evt.Payload.RootElement.TryGetProperty("node", out var n))
            node = n.GetString();
        if (evt.Payload.RootElement.TryGetProperty("next_node", out var nn))
            nextNode = nn.GetString();
        if (evt.Payload.RootElement.TryGetProperty("edge_condition", out var ec))
            edgeCondition = ec.GetString();
        if (evt.Payload.RootElement.TryGetProperty("edge_style", out var es))
            edgeStyle = es.GetString();
        // Absent when the publisher hasn't wired attempt for this call site — leave null so
        // the client keeps its last known value instead of overwriting it with a fabricated one.
        if (evt.Payload.RootElement.TryGetProperty("attempt", out var at))
            attempt = at.GetInt32();

        var payload = new
        {
            runId = evt.RunId,
            node,
            status = evt.Type,
            nextNode = nextNode ?? "",
            edgeCondition = edgeCondition ?? "",
            edgeStyle = edgeStyle ?? "",
            attempt,
        };

        await hub.Clients.Group($"run:{evt.RunId}").SendAsync("NodeStatusChanged", payload);
        logger.LogDebug("NodeStatusChanged pushed for run {RunId} node {Node}", evt.RunId, node);
    }

    /// <summary>The fields an activity event carries; EventType is null when the payload omits it.</summary>
    private sealed record Activity(
        string? Node, string? Message, string? TaskId, string? EventType, bool RequiresAttention, string Metadata)
    {
        internal static Activity Read(JsonElement root) => new(
            Text(root, "node"),
            Text(root, "message"),
            Text(root, "task_id"),
            Text(root, "event_type"),
            root.TryGetProperty("requires_attention", out var attention) && attention.GetBoolean(),
            root.TryGetProperty("metadata", out var metadata) ? metadata.GetRawText() : "{}");

        private static string? Text(JsonElement root, string field) =>
            root.TryGetProperty(field, out var value) ? value.GetString() : null;
    }

    private async Task PushActivityAsync(FactoryEvent evt, CancellationToken ct)
    {
        var activity = Activity.Read(evt.Payload.RootElement);
        await BroadcastActivityAsync(evt, activity, ct);

        if (activity.RequiresAttention)
            await PersistAttentionAsync(evt, activity, ct);
        if (activity.EventType is "quality_passed" or "quality_escalated")
            await PersistQualitySnapshotAsync(evt, activity.TaskId, activity.Metadata, ct);
        if (activity.EventType is "gate_approved" or "gate_rejected")
            await ResolveGateWaitingAsync(evt);
    }

    private async Task BroadcastActivityAsync(FactoryEvent evt, Activity activity, CancellationToken ct)
    {
        var payload = new
        {
            runId = evt.RunId,
            taskId = activity.TaskId,
            node = activity.Node,
            eventType = activity.EventType ?? evt.Type,
            message = activity.Message,
            metadata = activity.Metadata,
            requiresAttention = activity.RequiresAttention,
            timestamp = evt.Timestamp,
        };

        await hub.Clients.All.SendAsync("ActivityEvent", payload, ct);
        if (activity.TaskId is not null)
            await hub.Clients.Group($"task:{activity.TaskId}").SendAsync("ActivityEvent", payload, ct);
        await hub.Clients.Group($"run:{evt.RunId}").SendAsync("ActivityEvent", payload, ct);

        logger.LogDebug("ActivityEvent pushed for run {RunId}: {EventType}", evt.RunId, activity.EventType);
    }

    private async Task PersistAttentionAsync(FactoryEvent evt, Activity activity, CancellationToken ct)
    {
        if (!Guid.TryParse(evt.RunId, out var runGuid) || !Guid.TryParse(activity.TaskId, out var taskGuid)) return;

        try
        {
            await attention.CreateAsync(new AttentionItem
            {
                Id = Guid.NewGuid(),
                RunId = runGuid,
                TaskId = taskGuid,
                Node = activity.Node ?? "",
                EventType = activity.EventType ?? evt.Type,
                Message = activity.Message ?? "",
                Metadata = activity.Metadata,
                CreatedAt = DateTime.UtcNow,
            }, ct);
        }
        catch (Exception ex)
        {
            logger.LogError(ex, "Failed to persist attention item for run {RunId}", evt.RunId);
        }
    }

    // The operator has answered, so the prompt that asked them is no longer waiting.
    private async Task ResolveGateWaitingAsync(FactoryEvent evt)
    {
        if (!Guid.TryParse(evt.RunId, out var runGuid)) return;

        try
        {
            await attention.ResolveByRunAndTypeAsync(runGuid, "gate_waiting", "system");
        }
        catch (Exception ex)
        {
            logger.LogError(ex, "Failed to auto-resolve attention item for run {RunId}", evt.RunId);
        }
    }

    private async Task PersistQualitySnapshotAsync(
        FactoryEvent evt, string? taskId, string metadata, CancellationToken ct)
    {
        if (!Guid.TryParse(evt.RunId, out var runGuid)) return;
        if (!Guid.TryParse(taskId, out var taskGuid)) return;

        try
        {
            using var doc = JsonDocument.Parse(metadata);
            var root = doc.RootElement;

            var snapshot = new QualitySnapshot
            {
                Id = Guid.NewGuid(),
                RunId = runGuid,
                TaskId = taskGuid,
                Repo = root.TryGetProperty("repo", out var r) ? r.GetString() ?? "" : "",
                OverallScore = root.TryGetProperty("overall_score", out var os) ? os.GetDouble() : 0,
                AvgComplexity = root.TryGetProperty("avg_complexity", out var ac) ? ac.GetDouble() : 0,
                MaxComplexity = root.TryGetProperty("max_complexity", out var mc) ? mc.GetDouble() : 0,
                MaintainabilityIndex = root.TryGetProperty("maintainability_index", out var mi) ? mi.GetDouble() : 100,
                TotalViolations = root.TryGetProperty("total_violations", out var tv) ? tv.GetInt32() : 0,
                Violations = root.TryGetProperty("violations", out var v) ? v.GetRawText() : "[]",
                FilesAnalyzed = root.TryGetProperty("files_analyzed", out var fa) ? fa.GetInt32() : 0,
                CreatedAt = DateTime.UtcNow,
            };
            await qualityRepo.CreateAsync(snapshot, ct);
        }
        catch (Exception ex)
        {
            logger.LogError(ex, "Failed to persist quality snapshot for run {RunId}", evt.RunId);
        }
    }

    // Exposed for unit tests — mirrors the dispatch path without the stream consumer loop.
    internal Task DispatchForTestAsync(FactoryEvent evt) => DispatchAsync(evt, default);
}
