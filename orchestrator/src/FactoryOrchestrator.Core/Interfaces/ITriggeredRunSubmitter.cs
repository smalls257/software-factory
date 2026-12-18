namespace FactoryOrchestrator.Core.Interfaces;

// IsUnconfirmed: no run id in hand, but one may exist — a submission that threw on every
// attempt may still have started it. The caller must look for that run before declaring the firing failed;
// treating it as Failed would free the slot beside a live, unrecorded run. It defaults false so
// a result serialized before it existed still reads as before.
public sealed record TriggeredRunSubmission(Guid? RunId, string? Error, bool IsUnconfirmed = false)
{
    public static TriggeredRunSubmission Started(Guid runId) => new(runId, null);
    public static TriggeredRunSubmission Failed(string error) => new(null, error);
    public static TriggeredRunSubmission Unconfirmed(string reason) => new(null, reason, true);
}

/// Port contract for Trigger firing run submission.
/// Idempotent per firing: a firing produces at most one run, under an id fixed by the firing,
/// and that run can be found from the firing alone, so a retried or late submission never
/// starts a second one. Failed is definitive (SubmitRun refused it); a throw is retryable.
public interface ITriggeredRunSubmitter
{
    Task<TriggeredRunSubmission> SubmitAsync(Guid triggerId, Guid firingId, CancellationToken ct);

    /// The run this firing's submission started, once its run row exists; null before that.
    Task<Guid?> FindRunAsync(Guid firingId, CancellationToken ct);
}
