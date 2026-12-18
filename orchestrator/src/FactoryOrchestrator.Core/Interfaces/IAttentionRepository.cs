using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Core.Interfaces;

public interface IAttentionRepository
{
    Task<AttentionItem> CreateAsync(AttentionItem item, CancellationToken ct = default);
    Task<IReadOnlyList<AttentionItem>> ListAsync(
        bool? resolved = null,
        string? eventType = null,
        Guid? taskId = null,
        int limit = 50,
        CancellationToken ct = default);
    Task ResolveAsync(Guid id, string? resolvedBy = null, CancellationToken ct = default);
    Task ResolveByRunAndTypeAsync(
        Guid runId, string eventType, string? resolvedBy = null, CancellationToken ct = default);
    Task<int> UnresolvedCountAsync(CancellationToken ct = default);
}
