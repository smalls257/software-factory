using CSharpFunctionalExtensions;
using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Application.Worker;

/// <summary>
/// A cycle reached END (or failed unrouted). The repository decides, inside one Postgres
/// transaction, whether the loop continues or the run ends; this handler supplies the closure
/// that decision is made against and starts any Trigger firing the ending freed a slot for.
/// </summary>
public sealed class CompleteCycleHandler(
    ICycleLeaseRepository leases, IRunRepository runs, IPinSource pins, IFiringStarts firingStarts,
    ILogger<CompleteCycleHandler> log)
{
    public async Task<Result<CycleCompletion, LeaseFailure>> HandleAsync(CycleCompleteRequest request, CancellationToken ct)
    {
        var invalid = WorkerRequestValidation.RequireText("outputs_json", request.OutputsJson);
        if (invalid is not null)
            return Result.Failure<CycleCompletion, LeaseFailure>(invalid);
        var closure = await ClosureOfRunAsync(request.Lease, ct);
        if (closure.IsFailure)
            return Result.Failure<CycleCompletion, LeaseFailure>(closure.Error);
        var completion = await leases.CompleteAsync(request, closure.Value, ct);
        if (completion.IsSuccess && completion.Value is CycleCompletion.LoopStopped stopped)
            await StartFreedFiringsAsync(stopped, ct);
        return completion;
    }

    private async Task<Result<string, LeaseFailure>> ClosureOfRunAsync(CycleLeaseKey lease, CancellationToken ct)
    {
        var run = await runs.GetByIdAsync(lease.RunId, ct);
        if (run.HasNoValue || run.Value.PinId is not { } pinId)
            return Result.Failure<string, LeaseFailure>(new(LeaseFailureKind.CycleNotFound, $"run {lease.RunId} has no pin"));
        return (await pins.FetchAsync(pinId, ct)).ClosureJson;
    }

    // The ending is already committed and must be reported as such. A firing whose start failed
    // here keeps its slot in the Trigger runtime and is re-driven by the monitor's unstarted-firing sweep.
    private async Task StartFreedFiringsAsync(CycleCompletion.LoopStopped stopped, CancellationToken ct)
    {
        try
        {
            await firingStarts.StartAsync(stopped.PendingStarts, ct);
        }
        catch (Exception ex) when (ex is not OperationCanceledException)
        {
            log.LogError(ex, "Run ended but starting {Count} freed trigger firing(s) failed; the unstarted-firing sweep will retry", stopped.PendingStarts.Count);
        }
    }
}
