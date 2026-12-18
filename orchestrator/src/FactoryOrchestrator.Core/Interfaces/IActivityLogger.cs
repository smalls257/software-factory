namespace FactoryOrchestrator.Core.Interfaces;

public interface IActivityLogger
{
    Task LogAsync(Guid projectId, string level, string? agentRole, string message, CancellationToken ct = default);
    Task<IReadOnlyList<ActivityEntry>> ListAsync(Guid projectId, int limit = 200, CancellationToken ct = default);
}

public record ActivityEntry(Guid Id, Guid ProjectId, string Level, string? AgentRole, string Message, DateTime CreatedAt);
