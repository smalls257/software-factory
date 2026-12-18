using FactoryOrchestrator.Api.Hubs;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.AspNetCore.SignalR;

namespace FactoryOrchestrator.Api.Services;

public class SignalRTaskStatusNotifier(IHubContext<RunHub> hub) : ITaskStatusNotifier
{
    public Task NotifyTaskStatusChangedAsync(Guid taskId, string newStatus, CancellationToken ct) =>
        hub.Clients.All.SendAsync("TaskStatusChanged", new
        {
            taskId = taskId.ToString(),
            status = newStatus,
            timestamp = DateTime.UtcNow,
        }, ct);
}
