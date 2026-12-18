using CSharpFunctionalExtensions;
using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Application.Attachments;

/// <summary>
/// Delivers an event, an approval or a rejection to a Trigger's concurrency slot. Replaces the
/// per-Trigger workflow: the decision is the pure FiringDecider under a row lock, and what it
/// admits is started here, after the transaction that admitted it has committed.
/// </summary>
public interface IFiringEngine
{
    /// <summary>
    /// False when the input could not be delivered (the store failed, or the Trigger is gone).
    /// A failed Fire is written onto the firing as dispatch_failed, never only logged, so the row
    /// explains why nothing ran. Takes no token on purpose: once the row exists its contract must
    /// complete, and a caller hanging up must not leave a pending row nothing was told about.
    /// </summary>
    Task<bool> DeliverAsync(Guid triggerId, FiringInput input);
}

public sealed class TriggerFiringEngine(
    ITriggerRuntime runtime, ITriggeredRunSubmitter submitter, ITriggerFiringRepository firings,
    ILogger<TriggerFiringEngine> log) : IFiringEngine, IFiringStarts
{
    public async Task<bool> DeliverAsync(Guid triggerId, FiringInput input)
    {
        var decision = await TryDecideAsync(triggerId, input);
        if (decision.HasNoValue)
            return false;
        await StartAdmittedAsync(triggerId, decision.Value.Actions);
        return true;
    }

    private async Task<Maybe<FiringDecision>> TryDecideAsync(Guid triggerId, FiringInput input)
    {
        try
        {
            return await runtime.ApplyAsync(triggerId, input, CancellationToken.None);
        }
        catch (Exception ex)
        {
            log.LogError(ex, "Trigger {TriggerId} could not decide {Input}", triggerId, input);
            await RecordDispatchFailureAsync(input, ex);
            return Maybe<FiringDecision>.None;
        }
    }

    public async Task StartAsync(IReadOnlyList<FiringStart> starts, CancellationToken ct)
    {
        foreach (var start in starts)
            await StartFiringRunAsync(start.TriggerId, start.FiringId, ct);
    }

    private async Task StartAdmittedAsync(Guid triggerId, IReadOnlyList<FiringAction> actions)
    {
        foreach (var start in actions.OfType<FiringAction.StartRun>())
            await StartFiringRunAsync(triggerId, start.FiringId, CancellationToken.None);
    }

    // Anything that throws after the admission committed leaves the slot held and the firing
    // admitted-but-unstarted, which is exactly what ResumeUnstartedFirings sweeps for: the failure
    // is logged here and retried there, and the retry is idempotent per firing.
    private async Task StartFiringRunAsync(Guid triggerId, Guid firingId, CancellationToken ct)
    {
        try
        {
            var submitted = await submitter.SubmitAsync(triggerId, firingId, ct);
            await SettleAsync(triggerId, firingId, submitted, ct);
        }
        catch (Exception ex) when (ex is not OperationCanceledException)
        {
            log.LogError(ex, "Starting the run for firing {FiringId} of trigger {TriggerId} failed; the sweep will retry", firingId, triggerId);
        }
    }

    private async Task SettleAsync(Guid triggerId, Guid firingId, TriggeredRunSubmission submitted, CancellationToken ct)
    {
        if (submitted.RunId is Guid runId)
            await runtime.RecordRunStartedAsync(triggerId, firingId, runId, ct);
        else if (submitted.IsUnconfirmed)
            log.LogWarning("Firing {FiringId} of trigger {TriggerId} has an unconfirmed submission: {Reason}", firingId, triggerId, submitted.Error);
        else
            await FailStartAsync(triggerId, firingId, submitted.Error ?? "submission failed without a reason", ct);
    }

    private async Task FailStartAsync(Guid triggerId, Guid firingId, string detail, CancellationToken ct)
    {
        var decision = await runtime.ApplyAsync(triggerId, new FiringInput.StartFailed(firingId, detail), ct);
        if (decision.HasValue)
            await StartAdmittedAsync(triggerId, decision.Value.Actions);
    }

    private async Task RecordDispatchFailureAsync(FiringInput input, Exception ex)
    {
        if (input is not FiringInput.Fire fire)
            return;
        var detail = $"{ex.GetType().Name}: {ex.Message}";
        await firings.RecordOutcomeAsync(new FiringOutcomeRecord(fire.FiringId, FiringOutcome.DispatchFailed, detail, null, null), CancellationToken.None);
    }
}
