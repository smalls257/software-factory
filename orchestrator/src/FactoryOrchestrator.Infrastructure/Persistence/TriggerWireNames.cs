using FactoryOrchestrator.Core.Attachments;

namespace FactoryOrchestrator.Infrastructure.Persistence;

// Public: the Api layer renders and accepts these same tokens, so the enum <-> text mapping lives in one place.
public static class TriggerWireNames
{
    public static string Of(TriggerState s) => s switch { TriggerState.Active => "active", TriggerState.Paused => "paused", _ => throw Unknown(s) };
    public static string Of(TriggerApproval a) => a switch { TriggerApproval.None => "none", TriggerApproval.BeforeStart => "before_start", _ => throw Unknown(a) };
    public static string Of(TriggerConcurrency c) => c switch { TriggerConcurrency.Serialize => "serialize", TriggerConcurrency.AllowParallel => "allow_parallel", _ => throw Unknown(c) };

    public static string Of(FiringOutcome o) => o switch
    {
        FiringOutcome.Pending => "pending",
        FiringOutcome.AwaitingApproval => "awaiting_approval",
        FiringOutcome.Started => "started",
        FiringOutcome.Coalesced => "coalesced",
        FiringOutcome.Superseded => "superseded",
        FiringOutcome.SkippedPaused => "skipped_paused",
        FiringOutcome.SkippedUntrustedAuthor => "skipped_untrusted_author",
        FiringOutcome.RejectedPayload => "rejected_payload",
        FiringOutcome.RejectedByApprover => "rejected_by_approver",
        FiringOutcome.DispatchFailed => "dispatch_failed",
        _ => throw Unknown(o),
    };

    public static string Of(TriggerError e) => e switch
    {
        TriggerError.ProjectNotFound => "project_not_found",
        TriggerError.TriggerNotFound => "trigger_not_found",
        TriggerError.FiringNotFound => "firing_not_found",
        TriggerError.NameTaken => "name_taken",
        TriggerError.LoopRefNotExact => "loop_ref_not_exact",
        TriggerError.LoopVersionNotFound => "loop_version_not_found",
        TriggerError.LoopVersionUnsupported => "loop_version_unsupported",
        TriggerError.RepoNotRegistered => "repo_not_registered",
        TriggerError.BindingInvalid => "binding_invalid",
        TriggerError.MissingEventField => "missing_event_field",
        TriggerError.NotAwaitingApproval => "not_awaiting_approval",
        TriggerError.TriggerBusy => "trigger_busy",
        TriggerError.DuplicateFiring => "duplicate_firing",
        TriggerError.SchedulingUnavailable => "scheduling_unavailable",
        TriggerError.ConcurrentModification => "concurrent_modification",
        TriggerError.RenameNotSupported => "rename_not_supported",
    };

    public static TriggerState State(string s) => Parse(s, Enum.GetValues<TriggerState>(), Of);
    public static TriggerApproval Approval(string s) => Parse(s, Enum.GetValues<TriggerApproval>(), Of);
    public static TriggerConcurrency Concurrency(string s) => Parse(s, Enum.GetValues<TriggerConcurrency>(), Of);
    public static FiringOutcome Outcome(string s) => Parse(s, Enum.GetValues<FiringOutcome>(), Of);

    // Single() throws on an unknown token: the DB CHECK constraints should make that impossible.
    private static T Parse<T>(string wire, T[] all, Func<T, string> name) where T : struct, Enum =>
        all.Single(v => name(v) == wire);

    private static ArgumentOutOfRangeException Unknown<T>(T value) => new(nameof(value), value, $"unknown {typeof(T).Name}");
}
