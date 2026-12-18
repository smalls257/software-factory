using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Application.Runs;

/// The pin a submission's run is cut against: its id and content hash are all a run records.
public sealed record ResolvedSubmission(Guid PinId, string PinContentHash);

/// Turns a SubmitRunRequest's loop ref into the pin its run executes. No task is touched here:
/// every failure is a rejection SubmitRunHandler returns before any task row is written.
public interface ISubmissionResolver
{
    Task<Result<ResolvedSubmission, SubmitRunFailure>> ResolveAsync(SubmitRunRequest req, CancellationToken ct);
}

public sealed class SubmissionResolver(IPinResolver pinResolver) : ISubmissionResolver
{
    public async Task<Result<ResolvedSubmission, SubmitRunFailure>> ResolveAsync(SubmitRunRequest req, CancellationToken ct)
    {
        if (string.IsNullOrWhiteSpace(req.Loop))
            return Failure(SubmitRunError.InvalidSubmission, null);
        try
        {
            var pin = await pinResolver.ResolveAsync(
                req.Loop, req.Namespace, req.EffectiveLoopParams() ?? new Dictionary<string, object?>(), ct);
            return new ResolvedSubmission(pin.PinId, pin.ContentHash);
        }
        catch (InvalidLoopRefException ex)
        {
            return Failure(SubmitRunError.InvalidSubmission, ex.Message);
        }
        catch (PinLoopNotFoundException ex)
        {
            return Failure(SubmitRunError.PinNotFound, $"loop {req.Loop} not found: {ex.Message}");
        }
        catch (KeyNotFoundException ex)
        {
            return Failure(SubmitRunError.PinUnresolved, $"loop {req.Loop} did not resolve to a pin: {ex.Message}");
        }
        catch (PinStoreUnavailableException ex)
        {
            return Failure(SubmitRunError.PinStoreUnavailable, $"pin store unavailable for loop {req.Loop}: {ex.Message}");
        }
    }

    private static Result<ResolvedSubmission, SubmitRunFailure> Failure(SubmitRunError kind, string? detail) =>
        Result.Failure<ResolvedSubmission, SubmitRunFailure>(new SubmitRunFailure(kind, detail));
}
