using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Application.Webhooks;

/// Merged: the human accepted the PR, which is the answer to the run's gate. ClosedUnmerged:
/// the PR was abandoned, so the run behind it is cancelled.
public enum PrClosure { ClosedUnmerged, Merged }

public record HandlePrClosedCommand(string PrUrl, string HeadRef, PrClosure Closure = PrClosure.ClosedUnmerged) : ICommand;

public sealed class HandlePrClosedHandler(
    IRunRepository runs,
    IMediator mediator,
    ILogger<HandlePrClosedHandler> logger) : ICommandHandler<HandlePrClosedCommand>
{
    public async ValueTask<Unit> Handle(HandlePrClosedCommand cmd, CancellationToken ct)
    {
        if (!cmd.HeadRef.StartsWith("agent/")) return Unit.Value;

        var runMaybe = await runs.FindByPrUrlAsync(cmd.PrUrl, ct);
        if (runMaybe.HasNoValue) return Unit.Value;
        var run = runMaybe.Value;

        if (cmd.Closure == PrClosure.Merged)
            await ApproveWaitingGateAsync(run, ct);
        else
            await CancelOpenRunAsync(run, cmd.HeadRef, ct);
        return Unit.Value;
    }

    // A merge answers a gate only while the run is at one; a merge landing earlier or later is
    // not a decision, and approving then would be refused anyway.
    private async Task ApproveWaitingGateAsync(Run run, CancellationToken ct)
    {
        if (run.Status != RunStatus.WaitingGate)
        {
            logger.LogInformation("PR merged for run {RunId} while it is {Status}, not at a gate — nothing to approve", run.Id, run.Status);
            return;
        }
        if (!await runs.MergeAnswersGateAsync(run.Id, ct))
        {
            logger.LogInformation("PR merged for run {RunId}, which is waiting for a different approval; a person must give it", run.Id);
            return;
        }
        var approved = await mediator.Send(new ApproveGateCommand(run.Id, "PR merged", "github"), ct);
        if (approved.IsFailure)
            logger.LogWarning("PR merge could not approve the gate of run {RunId}: {Kind} ({Detail})", run.Id, approved.Error.Kind, approved.Error.Detail);
    }

    // GitHub does not redeliver a webhook the orchestrator answered, so a cancel that throws is
    // left to propagate: the caller's 5xx makes the failure visible and retryable.
    private async Task CancelOpenRunAsync(Run run, string headRef, CancellationToken ct)
    {
        if (run.Status is RunStatus.Completed or RunStatus.Failed or RunStatus.Cancelled) return;
        logger.LogInformation("PR closed for branch {Branch} — cancelling run {RunId}", headRef, run.Id);
        var cancelled = await mediator.Send(new CancelRunCommand(run.Id), ct);
        if (cancelled.IsFailure)
            logger.LogInformation("Run {RunId} was not cancelled by its closed PR: {Kind} ({Detail})", run.Id, cancelled.Error.Kind, cancelled.Error.Detail);
    }
}
