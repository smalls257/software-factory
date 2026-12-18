using FactoryOrchestrator.Core.Execution;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Application.Runs;

/// <summary>
/// Starts the runs of Trigger firings that a run's end (or cancel) admitted. The end commits in
/// one transaction but cutting a pin is an HTTP call, so the starts are performed after it.
/// </summary>
public interface IFiringStarts
{
    Task StartAsync(IReadOnlyList<FiringStart> starts, CancellationToken ct);
}

public static class FiringStartsExtensions
{
    /// <summary>
    /// Hands a committed cancel's admitted firings to the starter. The cancel already stands, and
    /// an admitted firing whose run was never recorded is re-listed by the Trigger sweep, so a
    /// starter that throws is logged loudly with that reason rather than undoing the cancel.
    /// </summary>
    public static async Task StartAfterCancelAsync(
        this IFiringStarts starter, RunCancellation cancellation, ILogger logger, CancellationToken ct)
    {
        if (cancellation.PendingStarts.Count == 0)
            return;
        try
        {
            await starter.StartAsync(cancellation.PendingStarts, ct);
        }
        catch (Exception ex) when (ex is not OperationCanceledException)
        {
            logger.LogError(ex,
                "Cancel of task {TaskId} committed but starting its {Count} admitted Trigger firing(s) failed; the unstarted-firing sweep will retry them",
                cancellation.TaskId, cancellation.PendingStarts.Count);
        }
    }
}
