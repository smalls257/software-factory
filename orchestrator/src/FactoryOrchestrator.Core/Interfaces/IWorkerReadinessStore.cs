using FactoryOrchestrator.Core.Execution;

namespace FactoryOrchestrator.Core.Interfaces;

/// <summary>Port for per-worker secret readiness; the Postgres store sits at the periphery (Buffer).</summary>
public interface IWorkerReadinessStore
{
    /// <summary>Replaces the worker's report and prunes reports older than 24 hours.</summary>
    Task UpsertAsync(WorkerSecretReadiness readiness, CancellationToken ct);

    Task<IReadOnlyList<WorkerSecretReadiness>> ListAsync(CancellationToken ct);
}
