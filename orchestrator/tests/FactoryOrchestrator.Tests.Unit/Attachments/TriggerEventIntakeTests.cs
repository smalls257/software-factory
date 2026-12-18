using FactoryOrchestrator.Application.Attachments;
using FactoryOrchestrator.Core.Attachments;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.Attachments;

public class TriggerEventIntakeTests
{
    private readonly InMemoryTriggerRepository _triggers = new();
    private readonly InMemoryFiringRepository _firings = new();
    private readonly InMemoryReceipts _receipts = new();
    private readonly InMemoryTriggerRuntime _runtime;
    private readonly StubRunSubmitter _submitter = new();

    public TriggerEventIntakeTests() => _runtime = new InMemoryTriggerRuntime(_triggers, _firings);

    private TriggerEventIntake Intake => new(
        _triggers, _firings, _receipts,
        new TriggerFiringEngine(_runtime, _submitter, _firings, NullLogger<TriggerFiringEngine>.Instance),
        NullLogger<TriggerEventIntake>.Instance);

    private Trigger Seed(FiringSpec firing, TriggerState state = TriggerState.Active, string field = "commit_sha")
    {
        var trigger = new Trigger(Guid.NewGuid(), Guid.NewGuid(), $"t-{Guid.NewGuid():N}", "l@1", "me/app",
            new Dictionary<string, TriggerBinding> { ["p"] = new TriggerBinding.FromEvent(field) },
            firing, state, TriggerApproval.None, TriggerConcurrency.Serialize, DateTime.UtcNow, DateTime.UtcNow);
        _triggers.Rows[trigger.Id] = trigger;
        return trigger;
    }

    private static readonly BranchMergeEvent MergeToMain = new("me/app", "main", "abc123");

    [Fact]
    public async Task MatchingMerge_RecordsAFiringAndStartsItsRun()
    {
        var trigger = Seed(new FiringSpec.BranchMerge("main"));
        var report = await Intake.AcceptAsync(MergeToMain, "merge:abc123", default);
        Assert.Equal(1, report.Started);
        var firing = Assert.Single(_firings.Rows.Values);
        Assert.Equal(FiringOutcome.Started, firing.Outcome);
        Assert.NotNull(firing.RunId);
        Assert.Equal("abc123", firing.EventPayload["commit_sha"]);
        Assert.Equal(trigger.Id, Assert.Single(_submitter.Submitted).TriggerId);
    }

    [Fact]
    public async Task SenderAbortAfterTheRowIsInserted_StillDelivers()
    {
        var trigger = Seed(new FiringSpec.BranchMerge("main"));
        var report = await Intake.AcceptAsync(MergeToMain, "merge:abc123", new CancellationToken(canceled: true));
        Assert.Equal(1, report.Started);
        Assert.Equal(trigger.Id, Assert.Single(_runtime.Applied).TriggerId);
        Assert.False(Assert.Single(_runtime.Tokens).CanBeCanceled);
    }

    [Fact]
    public async Task SameMergeDeliveredTwice_RecordsOneFiring()
    {
        Seed(new FiringSpec.BranchMerge("main"));
        await Intake.AcceptAsync(MergeToMain, "merge:abc123", default);
        var second = await Intake.AcceptAsync(MergeToMain, "merge:abc123", default);
        Assert.Equal(1, second.Duplicates);
        Assert.Single(_firings.Rows);
        Assert.Single(_submitter.Submitted);
    }

    [Fact]
    public async Task PausedTrigger_StillGetsAFiringRowMarkedSkippedPaused()
    {
        Seed(new FiringSpec.BranchMerge("main"), TriggerState.Paused);
        await Intake.AcceptAsync(MergeToMain, "merge:abc123", default);
        Assert.Equal(FiringOutcome.SkippedPaused, Assert.Single(_firings.Rows.Values).Outcome);
    }

    [Fact]
    public async Task NonMatchingBranch_RecordsNothingButTheReceipt()
    {
        Seed(new FiringSpec.BranchMerge("release"));
        var report = await Intake.AcceptAsync(MergeToMain, "merge:abc123", default);
        Assert.Equal(0, report.Matched);
        Assert.Empty(_firings.Rows);
        Assert.NotNull(await _receipts.LastReceivedAsync("me/app", "branch_merge"));
    }

    [Fact]
    public async Task RuntimeThrowing_RecordsDispatchFailed()
    {
        Seed(new FiringSpec.BranchMerge("main"));
        _runtime.Throws = new InvalidOperationException("postgres down");
        var report = await Intake.AcceptAsync(MergeToMain, "merge:abc123", default);
        Assert.Equal(1, report.DispatchFailed);
        var firing = Assert.Single(_firings.Rows.Values);
        Assert.Equal(FiringOutcome.DispatchFailed, firing.Outcome);
        Assert.Contains("postgres down", firing.OutcomeDetail);
    }

    [Fact]
    public async Task EventWithAWhitespaceBoundField_IsRejectedAndNotDelivered()
    {
        Seed(new FiringSpec.BranchMerge("main"));
        var report = await Intake.AcceptAsync(new BranchMergeEvent("me/app", "main", "  "), "merge:  ", default);
        Assert.Equal(1, report.Rejected);
        Assert.Empty(_runtime.Applied);
    }

    [Fact]
    public async Task EventWithAnEmptyBoundField_IsRejectedAndNotDelivered()
    {
        Seed(new FiringSpec.BranchMerge("main"));
        var report = await Intake.AcceptAsync(new BranchMergeEvent("me/app", "main", ""), "merge:", default);
        Assert.Equal(1, report.Rejected);
        Assert.Equal(FiringOutcome.RejectedPayload, Assert.Single(_firings.Rows.Values).Outcome);
        Assert.Empty(_runtime.Applied);
    }

    [Fact]
    public async Task OneTriggersFailure_DoesNotStopTheOthers()
    {
        var failing = Seed(new FiringSpec.BranchMerge("main"));
        var healthy = Seed(new FiringSpec.BranchMerge("main"));
        _firings.ThrowOnInsertFor = failing.Id;
        var report = await Intake.AcceptAsync(MergeToMain, "merge:abc123", default);
        Assert.Equal(2, report.Matched);
        Assert.Equal(1, report.Started);
        Assert.Equal(1, report.DispatchFailed);
        Assert.Equal(healthy.Id, Assert.Single(_submitter.Submitted).TriggerId);
    }
}
