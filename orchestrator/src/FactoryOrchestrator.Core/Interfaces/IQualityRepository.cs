using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Core.Interfaces;

public interface IQualityRepository
{
    Task<QualitySnapshot> CreateAsync(QualitySnapshot snapshot, CancellationToken ct = default);
    Task<IReadOnlyList<QualitySnapshot>> ListByProjectAsync(
        Guid projectId, int limit = 20, CancellationToken ct = default);
    Task<IReadOnlyList<QualitySnapshot>> ListByRepoAsync(
        string repo, int limit = 20, CancellationToken ct = default);
}
