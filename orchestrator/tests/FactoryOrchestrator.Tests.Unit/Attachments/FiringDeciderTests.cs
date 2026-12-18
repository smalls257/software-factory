using FactoryOrchestrator.Core.Attachments;

namespace FactoryOrchestrator.Tests.Unit.Attachments;

public class FiringDeciderTests
{
    private static readonly TriggerPolicy SerializeUnattended =
        new(TriggerState.Active, TriggerApproval.None, TriggerConcurrency.Serialize);
    private static readonly TriggerPolicy SerializeApproved =
        new(TriggerState.Active, TriggerApproval.BeforeStart, TriggerConcurrency.Serialize);
    private static readonly TriggerPolicy Parallel =
        new(TriggerState.Active, TriggerApproval.None, TriggerConcurrency.AllowParallel);
    private static readonly TriggerPolicy ParallelApproved =
        new(TriggerState.Active, TriggerApproval.BeforeStart, TriggerConcurrency.AllowParallel);
    private static readonly TriggerPolicy PausedApproved =
        new(TriggerState.Paused, TriggerApproval.BeforeStart, TriggerConcurrency.Serialize);
    private static readonly TriggerPolicy Paused =
        new(TriggerState.Paused, TriggerApproval.None, TriggerConcurrency.Serialize);

    private static TriggerRuntime Running(Guid firingId) => TriggerRuntime.Idle with { InFlight = [new InFlightRun(firingId, Guid.NewGuid())] };

    [Fact]
    public void Fire_WhenIdle_StartsAndReservesTheSlot()
    {
        var f = Guid.NewGuid();
        var d = FiringDecider.Decide(TriggerRuntime.Idle, new FiringInput.Fire(f), SerializeUnattended);
        Assert.Equal(new FiringAction[] { new FiringAction.StartRun(f) }, d.Actions);
        Assert.Equal(f, Assert.Single(d.Runtime.InFlight).FiringId);
    }

    [Fact]
    public void Fire_WhilePaused_IsRecordedSkippedAndNothingStarts()
    {
        var f = Guid.NewGuid();
        var d = FiringDecider.Decide(TriggerRuntime.Idle, new FiringInput.Fire(f), Paused);
        Assert.Equal(new FiringAction[] { new FiringAction.Record(f, FiringOutcome.SkippedPaused) }, d.Actions);
        Assert.True(d.Runtime.IsQuiescent);
    }

    [Fact]
    public void Fire_WhileARunIsInFlight_CoalescesIntoThePendingSlot()
    {
        var running = Guid.NewGuid();
        var f = Guid.NewGuid();
        var d = FiringDecider.Decide(Running(running), new FiringInput.Fire(f), SerializeUnattended);
        Assert.Equal(new FiringAction[] { new FiringAction.Record(f, FiringOutcome.Coalesced) }, d.Actions);
        Assert.Equal(f, d.Runtime.PendingFiringId);
    }

    [Fact]
    public void Fire_WhenAFiringIsAlreadyCoalesced_SupersedesItWithTheNewer()
    {
        var older = Guid.NewGuid();
        var newer = Guid.NewGuid();
        var runtime = Running(Guid.NewGuid()) with { PendingFiringId = older };
        var d = FiringDecider.Decide(runtime, new FiringInput.Fire(newer), SerializeUnattended);
        Assert.Contains(new FiringAction.Record(older, FiringOutcome.Superseded, $"superseded by {newer}", newer), d.Actions);
        Assert.Contains(new FiringAction.Record(newer, FiringOutcome.Coalesced), d.Actions);
        Assert.Equal(newer, d.Runtime.PendingFiringId);
    }

    [Fact]
    public void Fire_WhileAnEarlierFiringAwaitsApproval_ReplacesItAtTheHold()
    {
        var older = Guid.NewGuid();
        var newer = Guid.NewGuid();
        var runtime = TriggerRuntime.Idle with { AwaitingApproval = [older] };
        var d = FiringDecider.Decide(runtime, new FiringInput.Fire(newer), SerializeApproved);
        Assert.Contains(new FiringAction.Record(older, FiringOutcome.Superseded, $"superseded by {newer}", newer), d.Actions);
        Assert.Contains(new FiringAction.Record(newer, FiringOutcome.AwaitingApproval), d.Actions);
        Assert.Equal(new[] { newer }, d.Runtime.AwaitingApproval);
    }

    [Fact]
    public void Fire_UnderAllowParallel_StartsEvenWhileARunIsInFlight()
    {
        var f = Guid.NewGuid();
        var d = FiringDecider.Decide(Running(Guid.NewGuid()), new FiringInput.Fire(f), Parallel);
        Assert.Equal(new FiringAction[] { new FiringAction.StartRun(f) }, d.Actions);
        Assert.Equal(2, d.Runtime.InFlight.Count);
    }

    [Fact]
    public void Fire_WithApprovalRequired_HoldsInsteadOfStarting()
    {
        var f = Guid.NewGuid();
        var d = FiringDecider.Decide(TriggerRuntime.Idle, new FiringInput.Fire(f), SerializeApproved);
        Assert.Equal(new FiringAction[] { new FiringAction.Record(f, FiringOutcome.AwaitingApproval) }, d.Actions);
        Assert.Equal(new[] { f }, d.Runtime.AwaitingApproval);
    }

    [Fact]
    public void Approve_StartsTheHeldFiring()
    {
        var f = Guid.NewGuid();
        var d = FiringDecider.Decide(TriggerRuntime.Idle with { AwaitingApproval = [f] }, new FiringInput.Approve(f), SerializeApproved);
        Assert.Equal(new FiringAction[] { new FiringAction.StartRun(f) }, d.Actions);
        Assert.Empty(d.Runtime.AwaitingApproval);
    }

    [Fact]
    public void Approve_ForAFiringNoLongerAwaiting_DoesNothing()
    {
        var current = Guid.NewGuid();
        var stale = Guid.NewGuid();
        var runtime = TriggerRuntime.Idle with { AwaitingApproval = [current] };
        var d = FiringDecider.Decide(runtime, new FiringInput.Approve(stale), SerializeApproved);
        Assert.Empty(d.Actions);
        Assert.Equal(new[] { current }, d.Runtime.AwaitingApproval);
    }

    [Fact]
    public void Reject_RecordsTheApproverDecision()
    {
        var f = Guid.NewGuid();
        var d = FiringDecider.Decide(TriggerRuntime.Idle with { AwaitingApproval = [f] }, new FiringInput.Reject(f), SerializeApproved);
        Assert.Equal(new FiringAction[] { new FiringAction.Record(f, FiringOutcome.RejectedByApprover) }, d.Actions);
        Assert.True(d.Runtime.IsQuiescent);
    }

    [Fact]
    public void RunFinished_PromotesTheCoalescedFiring()
    {
        var running = Guid.NewGuid();
        var next = Guid.NewGuid();
        var d = FiringDecider.Decide(Running(running) with { PendingFiringId = next }, new FiringInput.RunFinished(running), SerializeUnattended);
        Assert.Equal(new FiringAction[] { new FiringAction.StartRun(next) }, d.Actions);
        Assert.Null(d.Runtime.PendingFiringId);
        Assert.Equal(next, Assert.Single(d.Runtime.InFlight).FiringId);
    }

    [Fact]
    public void RunFinished_WithApprovalRequired_HoldsTheCoalescedFiring()
    {
        var running = Guid.NewGuid();
        var next = Guid.NewGuid();
        var d = FiringDecider.Decide(Running(running) with { PendingFiringId = next }, new FiringInput.RunFinished(running), SerializeApproved);
        Assert.Equal(new FiringAction[] { new FiringAction.Record(next, FiringOutcome.AwaitingApproval) }, d.Actions);
        Assert.Equal(new[] { next }, d.Runtime.AwaitingApproval);
    }

    [Fact]
    public void RunFinished_WhilePausedWithACoalescedFiring_SkipsIt()
    {
        var running = Guid.NewGuid();
        var next = Guid.NewGuid();
        var d = FiringDecider.Decide(Running(running) with { PendingFiringId = next }, new FiringInput.RunFinished(running), Paused);
        Assert.Equal(new FiringAction[] { new FiringAction.Record(next, FiringOutcome.SkippedPaused, "trigger paused while coalesced") }, d.Actions);
        Assert.True(d.Runtime.IsQuiescent);
    }

    [Fact]
    public void StartFailed_RecordsDispatchFailureAndPromotesTheNext()
    {
        var failed = Guid.NewGuid();
        var next = Guid.NewGuid();
        var runtime = TriggerRuntime.Idle with { InFlight = [new InFlightRun(failed, null)], PendingFiringId = next };
        var d = FiringDecider.Decide(runtime, new FiringInput.StartFailed(failed, "pin cut: 422"), SerializeUnattended);
        Assert.Equal(new FiringAction.Record(failed, FiringOutcome.DispatchFailed, "pin cut: 422"), d.Actions[0]);
        Assert.Equal(new FiringAction.StartRun(next), d.Actions[1]);
    }

    // A Trigger PATCHed from allow_parallel to serialize can hold approvals while a run is in
    // flight; approving one must not start a second run beside it.
    [Fact]
    public void Approve_UnderSerializeWhileARunIsInFlight_TakesThePendingSlotPreApproved()
    {
        var running = Guid.NewGuid();
        var held = Guid.NewGuid();
        var runtime = Running(running) with { AwaitingApproval = [held] };
        var d = FiringDecider.Decide(runtime, new FiringInput.Approve(held), SerializeApproved);
        Assert.Equal(new FiringAction[] { new FiringAction.Record(held, FiringOutcome.Coalesced, "approved; waits for the run in flight") }, d.Actions);
        Assert.Equal(held, d.Runtime.PendingFiringId);
        Assert.True(d.Runtime.PendingApproved);
        Assert.Empty(d.Runtime.AwaitingApproval);
        Assert.Single(d.Runtime.InFlight);
    }

    [Fact]
    public void Approve_UnderSerializeWhileBusy_SupersedesTheEarlierPendingFiring()
    {
        var older = Guid.NewGuid();
        var held = Guid.NewGuid();
        var runtime = Running(Guid.NewGuid()) with { AwaitingApproval = [held], PendingFiringId = older };
        var d = FiringDecider.Decide(runtime, new FiringInput.Approve(held), SerializeApproved);
        Assert.Equal(new FiringAction.Record(older, FiringOutcome.Superseded, $"superseded by {held}", held), d.Actions[0]);
        Assert.Equal(held, d.Runtime.PendingFiringId);
        Assert.True(d.Runtime.PendingApproved);
    }

    [Fact]
    public void RunFinished_WithAPreApprovedPendingFiring_StartsItWithoutAskingAgain()
    {
        var running = Guid.NewGuid();
        var approved = Guid.NewGuid();
        var runtime = Running(running) with { PendingFiringId = approved, PendingApproved = true };
        var d = FiringDecider.Decide(runtime, new FiringInput.RunFinished(running), SerializeApproved);
        Assert.Equal(new FiringAction[] { new FiringAction.StartRun(approved) }, d.Actions);
        Assert.Null(d.Runtime.PendingFiringId);
        Assert.False(d.Runtime.PendingApproved);
        Assert.Equal(approved, Assert.Single(d.Runtime.InFlight).FiringId);
    }

    // Pause stops new events; it does not overrule an approval already given.
    [Fact]
    public void RunFinished_WhilePausedWithAPreApprovedPendingFiring_StillStartsIt()
    {
        var running = Guid.NewGuid();
        var approved = Guid.NewGuid();
        var runtime = Running(running) with { PendingFiringId = approved, PendingApproved = true };
        var d = FiringDecider.Decide(runtime, new FiringInput.RunFinished(running), PausedApproved);
        Assert.Equal(new FiringAction[] { new FiringAction.StartRun(approved) }, d.Actions);
    }

    [Fact]
    public void Fire_UnderSerializeWhileBusy_SupersedesEveryFiringAwaitingApproval()
    {
        var staleA = Guid.NewGuid();
        var staleB = Guid.NewGuid();
        var newer = Guid.NewGuid();
        var runtime = Running(Guid.NewGuid()) with { AwaitingApproval = [staleA, staleB] };
        var d = FiringDecider.Decide(runtime, new FiringInput.Fire(newer), SerializeApproved);
        Assert.Contains(new FiringAction.Record(staleA, FiringOutcome.Superseded, $"superseded by {newer}", newer), d.Actions);
        Assert.Contains(new FiringAction.Record(staleB, FiringOutcome.Superseded, $"superseded by {newer}", newer), d.Actions);
        Assert.Contains(new FiringAction.Record(newer, FiringOutcome.Coalesced), d.Actions);
        Assert.Empty(d.Runtime.AwaitingApproval);
        Assert.Equal(newer, d.Runtime.PendingFiringId);
    }

    [Fact]
    public void Fire_UnderSerializeWhileBusy_SupersedesAPreApprovedPendingFiringAndDropsItsApproval()
    {
        var approved = Guid.NewGuid();
        var newer = Guid.NewGuid();
        var runtime = Running(Guid.NewGuid()) with { PendingFiringId = approved, PendingApproved = true };
        var d = FiringDecider.Decide(runtime, new FiringInput.Fire(newer), SerializeApproved);
        Assert.Contains(new FiringAction.Record(approved, FiringOutcome.Superseded, $"superseded by {newer}", newer), d.Actions);
        Assert.Equal(newer, d.Runtime.PendingFiringId);
        Assert.False(d.Runtime.PendingApproved);
    }

    [Fact]
    public void Fire_AtTheIdleHold_ClearsThePendingSlotItSupersedes()
    {
        var pending = Guid.NewGuid();
        var held = Guid.NewGuid();
        var newer = Guid.NewGuid();
        var runtime = TriggerRuntime.Idle with { AwaitingApproval = [held], PendingFiringId = pending };
        var d = FiringDecider.Decide(runtime, new FiringInput.Fire(newer), SerializeApproved);
        Assert.Contains(new FiringAction.Record(pending, FiringOutcome.Superseded, $"superseded by {newer}", newer), d.Actions);
        Assert.Null(d.Runtime.PendingFiringId);
        Assert.Equal(new[] { newer }, d.Runtime.AwaitingApproval);
    }

    // A Trigger PATCHed from serialize to allow_parallel must not leave its coalesced firing
    // waiting for the run in flight, to start stale after newer firings.
    [Fact]
    public void AnyDecision_UnderAllowParallel_PromotesThePendingFiringFirst()
    {
        var pending = Guid.NewGuid();
        var newer = Guid.NewGuid();
        var runtime = Running(Guid.NewGuid()) with { PendingFiringId = pending };
        var d = FiringDecider.Decide(runtime, new FiringInput.Fire(newer), Parallel);
        Assert.Equal(new FiringAction[] { new FiringAction.StartRun(pending), new FiringAction.StartRun(newer) }, d.Actions);
        Assert.Null(d.Runtime.PendingFiringId);
        Assert.Equal(3, d.Runtime.InFlight.Count);
    }

    [Fact]
    public void Approve_UnderAllowParallelWhileARunIsInFlight_StartsBesideIt()
    {
        var held = Guid.NewGuid();
        var runtime = Running(Guid.NewGuid()) with { AwaitingApproval = [held] };
        var d = FiringDecider.Decide(runtime, new FiringInput.Approve(held), ParallelApproved);
        Assert.Equal(new FiringAction[] { new FiringAction.StartRun(held) }, d.Actions);
        Assert.Equal(2, d.Runtime.InFlight.Count);
    }

    [Fact]
    public void Fire_UnderAllowParallelWithApproval_HoldsBesideTheRunInFlight()
    {
        var f = Guid.NewGuid();
        var d = FiringDecider.Decide(Running(Guid.NewGuid()), new FiringInput.Fire(f), ParallelApproved);
        Assert.Equal(new FiringAction[] { new FiringAction.Record(f, FiringOutcome.AwaitingApproval) }, d.Actions);
        Assert.Equal(new[] { f }, d.Runtime.AwaitingApproval);
    }

    // R1: approvals left over from allow_parallel, in arrival order. Under serialize only the
    // newest may stay awaiting, so approving an older one can never displace a newer firing.
    [Fact]
    public void Approve_OfTheNewerLeftoverUnderSerialize_SupersedesTheOlderAndHoldsTheNewer()
    {
        Guid older = Guid.NewGuid(), newer = Guid.NewGuid();
        var runtime = Running(Guid.NewGuid()) with { AwaitingApproval = [older, newer] };
        var d = FiringDecider.Decide(runtime, new FiringInput.Approve(newer), SerializeApproved);
        Assert.Equal(new FiringAction[]
        {
            new FiringAction.Record(older, FiringOutcome.Superseded, $"superseded by {newer}", newer),
            new FiringAction.Record(newer, FiringOutcome.Coalesced, "approved; waits for the run in flight"),
        }, d.Actions);
        Assert.Equal(newer, d.Runtime.PendingFiringId);
        Assert.Empty(d.Runtime.AwaitingApproval);
    }

    [Fact]
    public void Approve_OfTheOlderLeftoverUnderSerialize_IsMootAndTheNewerKeepsWaiting()
    {
        Guid older = Guid.NewGuid(), newer = Guid.NewGuid();
        var runtime = Running(Guid.NewGuid()) with { AwaitingApproval = [older, newer] };
        var d = FiringDecider.Decide(runtime, new FiringInput.Approve(older), SerializeApproved);
        Assert.Equal(new FiringAction[] { new FiringAction.Record(older, FiringOutcome.Superseded, $"superseded by {newer}", newer) }, d.Actions);
        Assert.Null(d.Runtime.PendingFiringId);
        Assert.Equal(new[] { newer }, d.Runtime.AwaitingApproval);
    }

    // The order the approvals arrive in must not matter: newer-then-older ends with the newer held.
    [Fact]
    public void Approve_NewerThenOlderUnderSerialize_LeavesTheNewerHeld()
    {
        Guid older = Guid.NewGuid(), newer = Guid.NewGuid();
        var runtime = Running(Guid.NewGuid()) with { AwaitingApproval = [older, newer] };
        var afterNewer = FiringDecider.Decide(runtime, new FiringInput.Approve(newer), SerializeApproved).Runtime;
        var d = FiringDecider.Decide(afterNewer, new FiringInput.Approve(older), SerializeApproved);
        Assert.Empty(d.Actions);
        Assert.Equal(newer, d.Runtime.PendingFiringId);
        Assert.True(d.Runtime.PendingApproved);
    }

    [Fact]
    public void RunFinished_UnderSerialize_CollapsesLeftoverApprovalsToTheNewest()
    {
        Guid running = Guid.NewGuid(), older = Guid.NewGuid(), newer = Guid.NewGuid();
        var runtime = Running(running) with { AwaitingApproval = [older, newer] };
        var d = FiringDecider.Decide(runtime, new FiringInput.RunFinished(running), SerializeApproved);
        Assert.Equal(new FiringAction[] { new FiringAction.Record(older, FiringOutcome.Superseded, $"superseded by {newer}", newer) }, d.Actions);
        Assert.Equal(new[] { newer }, d.Runtime.AwaitingApproval);
    }

    [Fact]
    public void Approve_OfAnOlderFiringUnderAllowParallel_LeavesTheNewerAwaiting()
    {
        Guid older = Guid.NewGuid(), newer = Guid.NewGuid();
        var runtime = Running(Guid.NewGuid()) with { AwaitingApproval = [older, newer] };
        var d = FiringDecider.Decide(runtime, new FiringInput.Approve(older), ParallelApproved);
        Assert.Equal(new FiringAction[] { new FiringAction.StartRun(older) }, d.Actions);
        Assert.Equal(new[] { newer }, d.Runtime.AwaitingApproval);
    }

    // TriggerRuntime crosses continue-as-new as JSON; a runtime serialized before
    // PendingApproved existed must still load, as not pre-approved.
    [Fact]
    public void Runtime_SerializedWithoutPendingApproved_LoadsAsNotPreApproved()
    {
        var pending = Guid.NewGuid();
        var json = $$"""{"InFlight":[],"PendingFiringId":"{{pending}}","AwaitingApproval":[]}""";
        var runtime = System.Text.Json.JsonSerializer.Deserialize<TriggerRuntime>(json)!;
        Assert.Equal(pending, runtime.PendingFiringId);
        Assert.False(runtime.PendingApproved);
    }
}
