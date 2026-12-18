using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Application.Worker;

public sealed record ReportWorkerReadinessRequest(
    string? WorkerId, IReadOnlyList<string>? SecretNames, string? GitHubMode, IReadOnlyList<string>? Sources);

/// <summary>
/// Stamps the report with the server's clock: a worker's clock may drift, and staleness is judged
/// against when the control plane last heard from it.
/// </summary>
public sealed class ReportWorkerReadinessHandler(IWorkerReadinessStore store, TimeProvider clock)
{
    public async Task<UnitResult<string>> HandleAsync(ReportWorkerReadinessRequest request, CancellationToken ct)
    {
        var validated = WorkerSecretReadiness.Validate(
            request.WorkerId, request.SecretNames, request.GitHubMode, request.Sources, clock.GetUtcNow());
        if (validated.IsFailure) return UnitResult.Failure(validated.Error);
        await store.UpsertAsync(validated.Value, ct);
        return UnitResult.Success<string>();
    }
}
