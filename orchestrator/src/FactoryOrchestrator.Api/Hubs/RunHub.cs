using Microsoft.AspNetCore.SignalR;

namespace FactoryOrchestrator.Api.Hubs;

/// <summary>
/// SignalR hub for real-time run and node status updates.
///
/// Clients connect and optionally join task- or run-scoped groups:
///   connection.invoke("SubscribeToTask", taskId)
///   connection.invoke("SubscribeToRun",  runId)
///
/// Server pushes:
///   RunStatusChanged  { runId, taskId, status, prUrl?, error? }
///   NodeStatusChanged { runId, node, status }
/// </summary>
public class RunHub : Hub
{
    public async Task SubscribeToTask(string taskId) =>
        await Groups.AddToGroupAsync(Context.ConnectionId, $"task:{taskId}");

    public async Task SubscribeToRun(string runId) =>
        await Groups.AddToGroupAsync(Context.ConnectionId, $"run:{runId}");

    public async Task UnsubscribeFromTask(string taskId) =>
        await Groups.RemoveFromGroupAsync(Context.ConnectionId, $"task:{taskId}");

    public async Task UnsubscribeFromRun(string runId) =>
        await Groups.RemoveFromGroupAsync(Context.ConnectionId, $"run:{runId}");
}
