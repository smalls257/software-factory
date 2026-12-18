using FactoryOrchestrator.Application.Worker;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Models;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.Worker;

public class CompleteCycleTests
{
    private readonly StubLeaseRepository _leases = new();
    private readonly InMemoryRuns _runs = new();
    private readonly RecordingFiringStarts _starts = new();

    public CompleteCycleTests() =>
        _runs.Rows[WorkerFixtures.RunId] = new Run { Id = WorkerFixtures.RunId, PinId = WorkerFixtures.PinId };

    private CompleteCycleHandler Handler => new(_leases, _runs, new StubPinSource(), _starts, NullLogger<CompleteCycleHandler>.Instance);

    [Fact]
    public async Task DecidesAgainstTheClosureTheRunIsPinnedTo()
    {
        await Handler.HandleAsync(WorkerFixtures.Completion(), CancellationToken.None);

        Assert.Equal(WorkerFixtures.Pin().ClosureJson, Assert.Single(_leases.Completions).ClosureJson);
    }

    [Fact]
    public async Task WhenTheLoopContinues_StartsNoTriggerFiring()
    {
        var result = await Handler.HandleAsync(WorkerFixtures.Completion(), CancellationToken.None);

        Assert.Equal(1, Assert.IsType<CycleCompletion.ContinuedAsNew>(result.Value).NextCycle);
        Assert.Empty(_starts.Started);
    }

    [Fact]
    public async Task WhenTheLoopStops_StartsTheFiringsItsSlotFreed()
    {
        var freed = new FiringStart(Guid.NewGuid(), Guid.NewGuid());
        _leases.Completion = new CycleCompletion.LoopStopped(RunStatus.Completed, "max_cycles_reached", [freed]);

        await Handler.HandleAsync(WorkerFixtures.Completion(), CancellationToken.None);

        Assert.Equal(freed, Assert.Single(_starts.Started));
    }

    [Fact]
    public async Task WhenStartingAFreedFiringFails_StillReportsTheCommittedEnding()
    {
        _leases.Completion = new CycleCompletion.LoopStopped(RunStatus.Completed, "max_cycles_reached", [new(Guid.NewGuid(), Guid.NewGuid())]);
        _starts.Throws = new InvalidOperationException("context-service down");

        var result = await Handler.HandleAsync(WorkerFixtures.Completion(), CancellationToken.None);

        Assert.IsType<CycleCompletion.LoopStopped>(result.Value);
    }

    [Fact]
    public async Task RefusesEmptyOutputs_BeforeTouchingTheLease()
    {
        var result = await Handler.HandleAsync(WorkerFixtures.Completion(" "), CancellationToken.None);

        Assert.Equal(LeaseFailureKind.InvalidRequest, result.Error.Kind);
        Assert.Empty(_leases.Completions);
    }

    [Fact]
    public async Task WhenTheRunHasNoPin_FailsAsCycleNotFound()
    {
        _runs.Rows[WorkerFixtures.RunId].PinId = null;

        var result = await Handler.HandleAsync(WorkerFixtures.Completion(), CancellationToken.None);

        Assert.Equal(LeaseFailureKind.CycleNotFound, result.Error.Kind);
    }

    [Fact]
    public async Task PassesALostLeaseThroughUnchanged()
    {
        _leases.Completion = new LeaseFailure(LeaseFailureKind.RunEnded, "cancelled");

        var result = await Handler.HandleAsync(WorkerFixtures.Completion(), CancellationToken.None);

        Assert.Equal(LeaseFailureKind.RunEnded, result.Error.Kind);
        Assert.Empty(_starts.Started);
    }
}
