using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using Mediator;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Application.Runs;

/// Failure is typed, never silent: RunNotFound (404) and AlreadyEnded (409, the run's recorded
/// end stands and a cancel must not overwrite it).
public record CancelRunCommand(Guid RunId) : ICommand<Result<RunCancellation, RunControlFailure>>;

public sealed class CancelRunHandler(
    IRunControl runControl,
    IRunRepository runs,
    IFiringStarts firingStarts,
    ILogger<CancelRunHandler> logger) : ICommandHandler<CancelRunCommand, Result<RunCancellation, RunControlFailure>>
{
    private const string Reason = "run cancelled manually";

    public async ValueTask<Result<RunCancellation, RunControlFailure>> Handle(CancelRunCommand cmd, CancellationToken ct)
    {
        var cancelled = await runControl.CancelAsync(cmd.RunId, Reason, ct);
        if (cancelled.IsFailure)
            return cancelled;
        // The worker that held the run learns of the cancel on its next heartbeat; steps it left
        // open would otherwise read "running" forever.
        await RunStepHelpers.CloseOpenStepsAsync(cmd.RunId, "cancelled", runs, ct);
        await firingStarts.StartAfterCancelAsync(cancelled.Value, logger, ct);
        return cancelled;
    }
}
