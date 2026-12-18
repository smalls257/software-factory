using Microsoft.AspNetCore.SignalR;

namespace FactoryOrchestrator.Infrastructure.Events.Hubs;

/// <summary>
/// SignalR hub for real-time project-level updates.
///
/// Clients connect and subscribe to a project by ID:
///   connection.invoke("JoinProject", projectId)
///
/// Server pushes:
///   AgentActionTaken  { projectId, trigger, response, actionsCount, timestamp }
///   TaskStatusChanged { projectId, taskId, taskTitle, status }
/// </summary>
public class ProjectHub : Hub
{
    public async Task JoinProject(string projectId) =>
        await Groups.AddToGroupAsync(Context.ConnectionId, $"project:{projectId}");

    public async Task LeaveProject(string projectId) =>
        await Groups.RemoveFromGroupAsync(Context.ConnectionId, $"project:{projectId}");
}
