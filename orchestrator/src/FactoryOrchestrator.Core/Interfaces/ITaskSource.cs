using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Core.Interfaces;

public interface ITaskSource
{
    Task<Maybe<FactoryTask>> GetByIdAsync(Guid id, CancellationToken ct = default);
    Task<IReadOnlyList<FactoryTask>> ListAsync(
        FactoryTaskStatus? status = null, string? repo = null,
        Guid? projectId = null, int? limit = null, int? offset = null,
        CancellationToken ct = default);
    Task<FactoryTask> CreateAsync(FactoryTask task, CancellationToken ct = default);
}
