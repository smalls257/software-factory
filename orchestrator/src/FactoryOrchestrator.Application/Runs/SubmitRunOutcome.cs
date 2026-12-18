namespace FactoryOrchestrator.Application.Runs;

public enum SubmitRunError
{
    ProjectNotFound,
    TaskNotFound,
    TaskProjectMismatch,
    InvalidSubmission,
    // The task is Queued: the scheduler owns starting it (it claims only Queued). A submission
    // that also ran it would race the scheduler's claim into a second run of the same task.
    TaskOwnedByScheduler,
    // The task's status changed between the submission reading it and moving it to Running (an
    // enqueue, a scheduler claim). Distinct from TaskOwnedByScheduler: the task was eligible
    // when read, and the caller may simply retry against its new status.
    TaskStatusChanged,
    // The task is already Running under another claim: a live run (the scheduler's, another
    // submission's) is executing it. A second run would race the first to release the task, so
    // the caller waits for that run or cancels it. A repeat of the same submission (a Trigger
    // firing's retry) finds its task under its own claim and is not refused.
    TaskAlreadyRunning,
    // The task is a Trigger firing's run: it runs only through its Trigger (re-fire it), never
    // by a submission naming it -- that would be a second run the firing does not record.
    TaskOwnedByTriggerFiring,
    // The loop ref did not resolve to a pin. Kept apart from InvalidSubmission so a failing pin
    // cut is not mistaken for a malformed request in logs and metrics.
    PinUnresolved,
    // The pin store has no such loop version: the one case where "not found" is true.
    PinNotFound,
    // The pin store could not be asked or failed answering. Says nothing about the loop, so it
    // must not read as PinUnresolved; the same submission may succeed later.
    PinStoreUnavailable,
    // name@latest named a loop with no published version: there is nothing newest to run, and
    // guessing a version would put a run on something the owner never chose.
    LoopHasNoPublishedVersion,
    // Neither the request, the project nor the platform default for the run's sandbox mode named
    // an engine. The worker has no default of its own, so a run is refused rather than guessed.
    EngineNotChosen,
    // The sandbox mode or engine that was named is not one the platform offers.
    PlacementInvalid,
}

/// A rejected submission: what kind, and the reason the collaborator gave (when it gave one).
/// Carried in the error value so the HTTP layer can tell the caller why, not just that.
public sealed record SubmitRunFailure(SubmitRunError Kind, string? Detail = null)
{
    public static implicit operator SubmitRunFailure(SubmitRunError kind) => new(kind);

    public override string ToString() => Detail is null ? Kind.ToString() : $"{Kind}: {Detail}";
}

/// Placement is null only for a repeat of an already-started submission: the first attempt's
/// resolution is not re-derived, since the settings may have changed since.
public sealed record SubmitRunResult(Guid RunId, Guid TaskId, string DashboardUrl, RunPlacement? Placement = null);
