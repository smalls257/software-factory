using FactoryOrchestrator.Application.Attachments;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.Attachments;

public class TriggerFiringEngineTests
{
    private readonly InMemoryTriggerRepository _triggers = new();
    private readonly InMemoryFiringRepository _firings = new();
    private readonly InMemoryTriggerRuntime _runtime;
    private readonly StubRunSubmitter _submitter = new();

    public TriggerFiringEngineTests() => _runtime = new InMemoryTriggerRuntime(_triggers, _firings);

    private TriggerFiringEngine Engine => new(_runtime, _submitter, _firings, NullLogger<TriggerFiringEngine>.Instance);

    private Trigger Seed(TriggerConcurrency concurrency = TriggerConcurrency.Serialize)
    {
        var trigger = new Trigger(Guid.NewGuid(), Guid.NewGuid(), "deploy", "l@1", "me/app",
            new Dictionary<string, TriggerBinding>(), new FiringSpec.Manual(),
            TriggerState.Active, TriggerApproval.None, concurrency, DateTime.UtcNow, DateTime.UtcNow);
        _triggers.Rows[trigger.Id] = trigger;
        return trigger;
    }

    private async Task<Guid> AddPendingFiringAsync(Guid triggerId, string key)
    {
        var id = Guid.NewGuid();
        await _firings.TryInsertAsync(new NewFiring(id, triggerId, "manual", key, new Dictionary<string, string>(), FiringOutcome.Pending, null));
        return id;
    }

    [Fact]
    public async Task DeliverFire_AdmitsAndRecordsStartedRunIdInRuntimeAndFiring()
    {
        var trigger = Seed();
        var firingId = await AddPendingFiringAsync(trigger.Id, "k1");
        var runId = Guid.NewGuid();
        _submitter.Outcomes[firingId] = TriggeredRunSubmission.Started(runId);

        Assert.True(await Engine.DeliverAsync(trigger.Id, new FiringInput.Fire(firingId)));

        Assert.Equal(FiringOutcome.Started, _firings.Rows[firingId].Outcome);
        Assert.Equal(runId, _firings.Rows[firingId].RunId);
        Assert.Equal(runId, Assert.Single(_runtime.RuntimeOf(trigger.Id).InFlight).RunId);
    }

    [Fact]
    public async Task Serialize_CoalescesSecondFiring_AndPromotesItWhenFirstRunFinishes()
    {
        var trigger = Seed(TriggerConcurrency.Serialize);
        var first = await AddPendingFiringAsync(trigger.Id, "k1");
        var second = await AddPendingFiringAsync(trigger.Id, "k2");
        var run1 = Guid.NewGuid();
        var run2 = Guid.NewGuid();
        _submitter.Outcomes[first] = TriggeredRunSubmission.Started(run1);
        _submitter.Outcomes[second] = TriggeredRunSubmission.Started(run2);

        await Engine.DeliverAsync(trigger.Id, new FiringInput.Fire(first));
        await Engine.DeliverAsync(trigger.Id, new FiringInput.Fire(second));

        Assert.Equal(FiringOutcome.Coalesced, _firings.Rows[second].Outcome);
        Assert.Equal(second, _runtime.RuntimeOf(trigger.Id).PendingFiringId);

        var freed = await _runtime.ApplyAsync(trigger.Id, new FiringInput.RunFinished(first));
        var starts = freed.Value.Actions.OfType<FiringAction.StartRun>().Select(s => new FiringStart(trigger.Id, s.FiringId)).ToList();
        await Engine.StartAsync(starts, default);

        Assert.Equal(FiringOutcome.Started, _firings.Rows[second].Outcome);
        Assert.Equal(run2, _firings.Rows[second].RunId);
    }

    [Fact]
    public async Task FailedSubmission_RecordsDispatchFailedAndPromotesCoalescedFiring()
    {
        var trigger = Seed(TriggerConcurrency.Serialize);
        var first = await AddPendingFiringAsync(trigger.Id, "k1");
        var second = await AddPendingFiringAsync(trigger.Id, "k2");
        _submitter.Outcomes[first] = TriggeredRunSubmission.Failed("submit_run: PinUnresolved");
        var run2 = Guid.NewGuid();
        _submitter.Outcomes[second] = TriggeredRunSubmission.Started(run2);

        // Simulate firing 2 coalesced while firing 1 was admitted-but-unstarted.
        await _runtime.ApplyAsync(trigger.Id, new FiringInput.Fire(first));
        await _runtime.ApplyAsync(trigger.Id, new FiringInput.Fire(second));

        await Engine.StartAsync([new FiringStart(trigger.Id, first)], default);

        Assert.Equal(FiringOutcome.DispatchFailed, _firings.Rows[first].Outcome);
        Assert.Contains("PinUnresolved", _firings.Rows[first].OutcomeDetail);
        Assert.Equal(FiringOutcome.Started, _firings.Rows[second].Outcome);
        Assert.Equal(run2, _firings.Rows[second].RunId);
    }

    [Fact]
    public async Task UnconfirmedOrThrowingSubmission_LeavesSlotHeldWithoutRunIdForSweep()
    {
        var trigger = Seed();
        var f1 = await AddPendingFiringAsync(trigger.Id, "k1");
        _submitter.ThrowFor.Add(f1);

        Assert.True(await Engine.DeliverAsync(trigger.Id, new FiringInput.Fire(f1)));

        var slot = Assert.Single(_runtime.RuntimeOf(trigger.Id).InFlight);
        Assert.Equal(f1, slot.FiringId);
        Assert.Null(slot.RunId);
    }

    [Fact]
    public async Task ResumeUnstartedFirings_ReDrivesExpiredUnstartedSlots()
    {
        var trigger = Seed();
        var firingId = await AddPendingFiringAsync(trigger.Id, "k1");
        await _runtime.ApplyAsync(trigger.Id, new FiringInput.Fire(firingId));
        _runtime.UpdatedAt[trigger.Id] = DateTime.UtcNow.AddMinutes(-5);
        var runId = Guid.NewGuid();
        _submitter.Outcomes[firingId] = TriggeredRunSubmission.Started(runId);

        var resumed = await new ResumeUnstartedFiringsHandler(_runtime, Engine, NullLogger<ResumeUnstartedFiringsHandler>.Instance)
            .HandleAsync(CancellationToken.None);

        Assert.Equal(1, resumed);
        Assert.Equal(FiringOutcome.Started, _firings.Rows[firingId].Outcome);
        Assert.Equal(runId, _firings.Rows[firingId].RunId);
    }
}
