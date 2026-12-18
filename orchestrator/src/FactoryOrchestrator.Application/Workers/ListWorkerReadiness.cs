using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Application.Workers;

public sealed record WorkerReadinessView(WorkerSecretReadiness Readiness, bool Stale);

public sealed class ListWorkerReadinessHandler(IWorkerReadinessStore store, TimeProvider clock)
{
    // Workers report about every minute; three minutes tolerates two missed reports before a worker looks gone.
    public static readonly TimeSpan StaleAfter = TimeSpan.FromMinutes(3);

    public async Task<IReadOnlyList<WorkerReadinessView>> HandleAsync(CancellationToken ct)
    {
        var now = clock.GetUtcNow();
        var reports = await store.ListAsync(ct);
        return reports.Select(r => new WorkerReadinessView(r, now - r.ReportedAt > StaleAfter)).ToList();
    }
}
