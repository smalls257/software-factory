namespace FactoryOrchestrator.Core.Attachments;

public sealed record InFlightRun(Guid FiringId, Guid? RunId);

// PendingApproved marks a pending firing an approver already approved, so promotion starts it
// without asking again. It defaults false so a runtime serialized before it existed still loads.
public sealed record TriggerRuntime(
    IReadOnlyList<InFlightRun> InFlight, Guid? PendingFiringId, IReadOnlyList<Guid> AwaitingApproval, bool PendingApproved = false)
{
    public static TriggerRuntime Idle { get; } = new([], null, []);
    public bool IsIdle => InFlight.Count == 0 && AwaitingApproval.Count == 0;
    public bool IsQuiescent => IsIdle && PendingFiringId is null;

    public TriggerRuntime WithoutInFlight(Guid firingId) =>
        this with { InFlight = InFlight.Where(r => r.FiringId != firingId).ToList() };

    public TriggerRuntime WithRunId(Guid firingId, Guid runId) =>
        this with { InFlight = InFlight.Select(r => r.FiringId == firingId ? r with { RunId = runId } : r).ToList() };
}

public abstract record FiringInput
{
    private FiringInput() { }
    public sealed record Fire(Guid FiringId) : FiringInput;
    public sealed record Approve(Guid FiringId) : FiringInput;
    public sealed record Reject(Guid FiringId) : FiringInput;
    public sealed record RunFinished(Guid FiringId) : FiringInput;
    public sealed record StartFailed(Guid FiringId, string Detail) : FiringInput;
}

public abstract record FiringAction
{
    private FiringAction() { }
    public sealed record StartRun(Guid FiringId) : FiringAction;
    public sealed record Record(Guid FiringId, FiringOutcome Outcome, string? Detail = null, Guid? SupersededBy = null) : FiringAction;
}

public sealed record FiringDecision(TriggerRuntime Runtime, IReadOnlyList<FiringAction> Actions);

/// Every pause, approval and concurrency rule of the Trigger tier, as a pure function, so
/// the rules are tested without I/O and the runtime adapter stays a thin shell.
public static class FiringDecider
{
    public static FiringDecision Decide(TriggerRuntime runtime, FiringInput input, TriggerPolicy policy)
    {
        var released = ReleasePendingUnderParallel(runtime, policy);
        var collapsed = CollapseAwaitingUnderSerialize(released.Runtime, input, policy);
        var decision = DecideInput(collapsed.Runtime, input, policy);
        return new(decision.Runtime, [.. released.Actions, .. collapsed.Actions, .. decision.Actions]);
    }

    private static FiringDecision DecideInput(TriggerRuntime runtime, FiringInput input, TriggerPolicy policy) => input switch
    {
        FiringInput.Fire fire => OnFire(runtime, fire.FiringId, policy),
        FiringInput.Approve approve => OnApprove(runtime, approve.FiringId, policy),
        FiringInput.Reject reject => OnReject(runtime, reject.FiringId),
        FiringInput.RunFinished done => PromotePending(runtime.WithoutInFlight(done.FiringId), policy, []),
        FiringInput.StartFailed failed => PromotePending(runtime.WithoutInFlight(failed.FiringId), policy,
            [new FiringAction.Record(failed.FiringId, FiringOutcome.DispatchFailed, failed.Detail)]),
        _ => throw new ArgumentOutOfRangeException(nameof(input), input, "unknown firing input"),
    };

    // The pending slot exists only to serialize. After a PATCH to allow_parallel, a firing left
    // there would wait on the run in flight and start stale, after newer firings.
    private static FiringDecision ReleasePendingUnderParallel(TriggerRuntime runtime, TriggerPolicy policy) =>
        policy.Concurrency == TriggerConcurrency.AllowParallel ? PromotePending(runtime, policy, []) : new(runtime, []);

    // Approvals left over from allow_parallel, after a PATCH to serialize. Serialize holds one
    // firing at a time, and an approver must never end up running an older commit than a newer
    // firing still waiting — whichever order the approvals arrive in. Collapsing to the newest
    // (AwaitingApproval is in arrival order) is the same rule Coalesce applies to a new Fire;
    // keeping the older one approvable would let it take the slot ahead of, or displace, the newer.
    // A Fire is left alone: Coalesce supersedes every held firing itself, naming the Fire as newer.
    private static FiringDecision CollapseAwaitingUnderSerialize(TriggerRuntime runtime, FiringInput input, TriggerPolicy policy)
    {
        if (input is FiringInput.Fire || policy.Concurrency != TriggerConcurrency.Serialize || runtime.AwaitingApproval.Count < 2)
            return new(runtime, []);
        var newest = runtime.AwaitingApproval[^1];
        return new(runtime with { AwaitingApproval = [newest] },
            runtime.AwaitingApproval.SkipLast(1).Select(older => Superseded(older, newest)).ToList());
    }

    private static FiringDecision OnFire(TriggerRuntime runtime, Guid firingId, TriggerPolicy policy)
    {
        if (policy.State == TriggerState.Paused)
            return new(runtime, [new FiringAction.Record(firingId, FiringOutcome.SkippedPaused)]);
        if (policy.Concurrency == TriggerConcurrency.AllowParallel || runtime.IsQuiescent)
            return Admit(runtime, firingId, policy, []);
        return Coalesce(runtime, firingId, policy);
    }

    // Serialize while busy. The newer firing supersedes every held one — pending or awaiting
    // approval — so an approver never approves a stale commit. With nothing in flight it is
    // admitted at once; otherwise it takes the pending slot.
    private static FiringDecision Coalesce(TriggerRuntime runtime, Guid firingId, TriggerPolicy policy)
    {
        var displaced = Displaced(runtime, firingId);
        var cleared = runtime with { AwaitingApproval = [], PendingFiringId = null, PendingApproved = false };
        if (runtime.InFlight.Count == 0)
            return Admit(cleared, firingId, policy, displaced);
        return new(cleared with { PendingFiringId = firingId },
            [.. displaced, new FiringAction.Record(firingId, FiringOutcome.Coalesced)]);
    }

    private static List<FiringAction> Displaced(TriggerRuntime runtime, Guid newer)
    {
        var displacedIds = runtime.AwaitingApproval.ToList();
        if (runtime.PendingFiringId is Guid pending)
            displacedIds.Add(pending);
        return displacedIds.Select(id => Superseded(id, newer)).ToList();
    }

    private static FiringAction Superseded(Guid firingId, Guid newer) =>
        new FiringAction.Record(firingId, FiringOutcome.Superseded, $"superseded by {newer}", newer);

    private static FiringDecision Admit(TriggerRuntime runtime, Guid firingId, TriggerPolicy policy, IReadOnlyList<FiringAction> prior)
    {
        if (policy.Approval == TriggerApproval.BeforeStart)
            return new(runtime with { AwaitingApproval = [.. runtime.AwaitingApproval, firingId] },
                [.. prior, new FiringAction.Record(firingId, FiringOutcome.AwaitingApproval)]);
        return Start(runtime, firingId, prior);
    }

    private static FiringDecision Start(TriggerRuntime runtime, Guid firingId, IReadOnlyList<FiringAction> prior) =>
        new(runtime with { InFlight = [.. runtime.InFlight, new InFlightRun(firingId, null)] },
            [.. prior, new FiringAction.StartRun(firingId)]);

    // An explicit human approval starts the run even if the trigger was paused after the
    // firing was held: pause stops new events, it does not overrule a decision already asked for.
    private static FiringDecision OnApprove(TriggerRuntime runtime, Guid firingId, TriggerPolicy policy)
    {
        if (!runtime.AwaitingApproval.Contains(firingId))
            return new(runtime, []);
        var held = runtime with { AwaitingApproval = runtime.AwaitingApproval.Where(id => id != firingId).ToList() };
        if (IsSerializedBehindARun(held, policy))
            return HoldApproved(held, firingId);
        return Start(held, firingId, []);
    }

    // Under serialize an approval given while a run is in flight waits its turn in the pending
    // slot, already approved, so promotion starts it without asking the approver twice.
    private static FiringDecision HoldApproved(TriggerRuntime runtime, Guid firingId)
    {
        List<FiringAction> displaced = runtime.PendingFiringId is Guid older ? [Superseded(older, firingId)] : [];
        return new(runtime with { PendingFiringId = firingId, PendingApproved = true },
            [.. displaced, new FiringAction.Record(firingId, FiringOutcome.Coalesced, "approved; waits for the run in flight")]);
    }

    private static FiringDecision OnReject(TriggerRuntime runtime, Guid firingId)
    {
        if (!runtime.AwaitingApproval.Contains(firingId))
            return new(runtime, []);
        return new(runtime with { AwaitingApproval = runtime.AwaitingApproval.Where(id => id != firingId).ToList() },
            [new FiringAction.Record(firingId, FiringOutcome.RejectedByApprover)]);
    }

    // A pre-approved firing starts even when paused, for the same reason OnApprove does.
    private static FiringDecision PromotePending(TriggerRuntime runtime, TriggerPolicy policy, IReadOnlyList<FiringAction> prior)
    {
        if (runtime.PendingFiringId is not Guid next || IsSerializedBehindARun(runtime, policy))
            return new(runtime, prior);
        var promoted = runtime with { PendingFiringId = null, PendingApproved = false };
        if (runtime.PendingApproved)
            return Start(promoted, next, prior);
        if (policy.State == TriggerState.Paused)
            return new(promoted, [.. prior, new FiringAction.Record(next, FiringOutcome.SkippedPaused, "trigger paused while coalesced")]);
        return Admit(promoted, next, policy, prior);
    }

    private static bool IsSerializedBehindARun(TriggerRuntime runtime, TriggerPolicy policy) =>
        policy.Concurrency == TriggerConcurrency.Serialize && runtime.InFlight.Count > 0;
}
