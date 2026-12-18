using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Infrastructure.Jira;

public sealed class InternalTaskSource(ITaskRepository _repo) : ITaskSource
{
    public Task<Maybe<FactoryTask>> GetByIdAsync(Guid id, CancellationToken ct = default) =>
        _repo.GetByIdAsync(id, ct);

    public Task<IReadOnlyList<FactoryTask>> ListAsync(
        FactoryTaskStatus? status = null, string? repo = null,
        Guid? projectId = null, int? limit = null, int? offset = null,
        CancellationToken ct = default) =>
        _repo.ListAsync(status, repo, projectId, title: null, limit, offset, ct: ct);

    public Task<FactoryTask> CreateAsync(FactoryTask task, CancellationToken ct = default) =>
        _repo.CreateAsync(task, ct);
}
