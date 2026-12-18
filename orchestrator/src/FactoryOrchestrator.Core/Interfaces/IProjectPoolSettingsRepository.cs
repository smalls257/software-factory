using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Core.Interfaces;

public interface IProjectPoolSettingsRepository
{
    Task<ProjectPoolSettings> GetAsync(Guid projectId, CancellationToken ct);
}
