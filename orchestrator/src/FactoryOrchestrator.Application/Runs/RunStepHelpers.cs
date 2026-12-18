using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Application.Runs;

/// <summary>
/// Shared step-cleanup logic used by cancellation and completion handlers.
/// When a run ends unexpectedly (cancellation, crash) the Python PATCH call
/// that closes the active step may never arrive — leave steps with completedAt=null
/// and status="running" forever otherwise.
/// </summary>
internal static class RunStepHelpers
{
    internal static async Task CloseOpenStepsAsync(
        Guid runId,
        string terminalStatus,
        IRunRepository runs,
        CancellationToken ct = default)
    {
        var steps = await runs.ListStepsAsync(runId, ct);
        await Task.WhenAll(steps
            .Where(s => s.CompletedAt is null)
            .Select(s =>
            {
                s.Status = terminalStatus;
                s.CompletedAt = DateTime.UtcNow;
                return runs.UpdateStepAsync(s, ct);
            }));
    }
}
