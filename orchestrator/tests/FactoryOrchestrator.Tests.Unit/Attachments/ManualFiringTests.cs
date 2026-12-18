using FactoryOrchestrator.Application.Attachments;
using FactoryOrchestrator.Core.Attachments;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.Attachments;

public class ManualFiringTests
{
    private readonly InMemoryTriggerRepository _triggers = new();
    private readonly InMemoryFiringRepository _firings = new();
    private readonly InMemoryTriggerRuntime _runtime;
    private readonly StubRunSubmitter _submitter = new();

    public ManualFiringTests() => _runtime = new InMemoryTriggerRuntime(_triggers, _firings);

    private TriggerFiringEngine Engine => new(_runtime, _submitter, _firings, NullLogger<TriggerFiringEngine>.Instance);
    private FireTriggerHandler Fire => new(_triggers, _firings, Engine);
    private DecideApprovalHandler Decide => new(_firings, Engine);

    private Trigger Seed(TriggerApproval approval = TriggerApproval.BeforeStart, params (string Param, string Field)[] fromEvent)
    {
        var bindings = fromEvent.ToDictionary(b => b.Param, b => (TriggerBinding)new TriggerBinding.FromEvent(b.Field));
        var trigger = new Trigger(Guid.NewGuid(), Guid.NewGuid(), "manual", "l@1", "me/app", bindings, new FiringSpec.Manual(),
            TriggerState.Active, approval, TriggerConcurrency.Serialize, DateTime.UtcNow, DateTime.UtcNow);
        _triggers.Rows[trigger.Id] = trigger;
        return trigger;
    }

    [Fact]
    public async Task Fire_RecordsAndAdmitsAwaitingApprovalUnderBeforeStartPolicy()
    {
        var trigger = Seed(TriggerApproval.BeforeStart, ("sha", "commit_sha"));
        var result = await Fire.HandleAsync(trigger.Id, new Dictionary<string, string> { ["commit_sha"] = "abc" }, null, default);
        Assert.Equal(FiringOutcome.AwaitingApproval, result.Value.Outcome);
        Assert.Contains(result.Value.Id, _runtime.RuntimeOf(trigger.Id).AwaitingApproval);
    }

    [Fact]
    public async Task Fire_WithoutABoundEventField_IsRecordedRejectedAndNotDelivered()
    {
        var trigger = Seed(TriggerApproval.BeforeStart, ("sha", "commit_sha"));
        var result = await Fire.HandleAsync(trigger.Id, new Dictionary<string, string>(), null, default);
        Assert.Equal(TriggerError.MissingEventField, result.Error.Code);
        Assert.Contains("commit_sha", result.Error.Detail);
        Assert.Equal(FiringOutcome.RejectedPayload, Assert.Single(_firings.Rows.Values).Outcome);
        Assert.Empty(_runtime.Applied);
    }

    [Theory]
    [InlineData("")]
    [InlineData("   ")]
    public async Task Fire_WithABlankBoundEventField_IsRecordedRejectedAndNotDelivered(string blank)
    {
        var trigger = Seed(TriggerApproval.BeforeStart, ("sha", "commit_sha"));
        var result = await Fire.HandleAsync(trigger.Id, new Dictionary<string, string> { ["commit_sha"] = blank }, null, default);
        Assert.Equal(TriggerError.MissingEventField, result.Error.Code);
        Assert.Equal(FiringOutcome.RejectedPayload, Assert.Single(_firings.Rows.Values).Outcome);
        Assert.Empty(_runtime.Applied);
    }

    [Fact]
    public async Task Fire_TwiceWithOneIdempotencyKey_IsADuplicate()
    {
        var trigger = Seed();
        await Fire.HandleAsync(trigger.Id, new Dictionary<string, string>(), "k", default);
        var second = await Fire.HandleAsync(trigger.Id, new Dictionary<string, string>(), "k", default);
        Assert.Equal(TriggerError.DuplicateFiring, second.Error.Code);
        Assert.Single(_runtime.Applied);
    }

    [Fact]
    public async Task Fire_WhenTriggerDisappearsBeforeDelivery_ReturnsSchedulingUnavailable()
    {
        var trigger = Seed();
        var engine = new MissingTriggerEngine();
        var result = await new FireTriggerHandler(_triggers, _firings, engine).HandleAsync(
            trigger.Id, new Dictionary<string, string>(), null, default);
        Assert.Equal(TriggerError.SchedulingUnavailable, result.Error.Code);
    }

    [Fact]
    public async Task Fire_WhenTheRuntimeThrows_RecordsDispatchFailedWithTheCause()
    {
        var trigger = Seed();
        _runtime.Throws = new InvalidOperationException("postgres locked");
        var result = await Fire.HandleAsync(trigger.Id, new Dictionary<string, string>(), null, default);
        Assert.Equal(TriggerError.SchedulingUnavailable, result.Error.Code);
        var firing = Assert.Single(_firings.Rows.Values);
        Assert.Equal(FiringOutcome.DispatchFailed, firing.Outcome);
        Assert.Contains("InvalidOperationException", firing.OutcomeDetail);
        Assert.Contains("postgres locked", firing.OutcomeDetail);
    }

    // Once the row exists its contract must complete: a client abort after the insert must not
    // leave a pending row nothing was told about.
    [Fact]
    public async Task Fire_WhenTheCallerAbortsAfterTheRowIsInserted_StillDelivers()
    {
        var trigger = Seed();
        await Fire.HandleAsync(trigger.Id, new Dictionary<string, string>(), null, new CancellationToken(canceled: true));
        Assert.Equal(FiringOutcome.AwaitingApproval, Assert.Single(_firings.Rows.Values).Outcome);
        Assert.False(Assert.Single(_runtime.Tokens).CanBeCanceled);
    }

    [Fact]
    public async Task Fire_WhenTheCallerAbortsAndTheRuntimeThrows_StillRecordsDispatchFailed()
    {
        var trigger = Seed();
        _runtime.Throws = new InvalidOperationException("postgres down");
        await Fire.HandleAsync(trigger.Id, new Dictionary<string, string>(), null, new CancellationToken(canceled: true));
        Assert.Equal(FiringOutcome.DispatchFailed, Assert.Single(_firings.Rows.Values).Outcome);
    }

    [Fact]
    public async Task Approve_ForAFiringNotAwaitingApproval_Is409AndLeavesRuntimeUntouched()
    {
        var trigger = Seed();
        var firingId = Guid.NewGuid();
        await _firings.TryInsertAsync(new NewFiring(firingId, trigger.Id, "manual", "x", new Dictionary<string, string>(), FiringOutcome.Superseded, null));
        var result = await Decide.HandleAsync(trigger.Id, firingId, ApprovalVerdict.Approve, default);
        Assert.Equal(TriggerError.NotAwaitingApproval, result.Error.Code);
        Assert.Empty(_runtime.Applied);
    }

    [Fact]
    public async Task Reject_ForAnAwaitingFiring_RecordsRejectedByApprover()
    {
        var trigger = Seed();
        var fired = await Fire.HandleAsync(trigger.Id, new Dictionary<string, string>(), null, default);
        var result = await Decide.HandleAsync(trigger.Id, fired.Value.Id, ApprovalVerdict.Reject, default);
        Assert.True(result.IsSuccess);
        Assert.Equal(FiringOutcome.RejectedByApprover, (await _firings.GetAsync(fired.Value.Id)).Value.Outcome);
    }

    private sealed class MissingTriggerEngine : IFiringEngine
    {
        public Task<bool> DeliverAsync(Guid triggerId, FiringInput input) => Task.FromResult(false);
    }
}
