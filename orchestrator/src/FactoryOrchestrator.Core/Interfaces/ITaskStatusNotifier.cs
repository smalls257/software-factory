namespace FactoryOrchestrator.Core.Interfaces;

public interface ITaskStatusNotifier
{
    Task NotifyTaskStatusChangedAsync(Guid taskId, string newStatus, CancellationToken ct = default);
}
