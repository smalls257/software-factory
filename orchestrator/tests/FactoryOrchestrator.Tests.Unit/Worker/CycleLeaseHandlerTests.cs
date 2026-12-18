using FactoryOrchestrator.Application.Worker;
using FactoryOrchestrator.Core.Execution;

namespace FactoryOrchestrator.Tests.Unit.Worker;

public class CycleLeaseHandlerTests
{
    private readonly StubLeaseRepository _leases = new();

    [Fact]
    public async Task Heartbeat_ReportsACancelTheRepositorySawOnTheRun()
    {
        _leases.Renewal = new HeartbeatResult(true, WorkerFixtures.Expiry);

        var result = await new HeartbeatCycleHandler(_leases).HandleAsync(WorkerFixtures.Lease, CancellationToken.None);

        Assert.True(result.Value.CancelRequested);
    }

    [Fact]
    public async Task Heartbeat_WhenTheLeaseWasLost_FailsWithLeaseLost()
    {
        _leases.Renewal = new LeaseFailure(LeaseFailureKind.LeaseLost, "expired");

        var result = await new HeartbeatCycleHandler(_leases).HandleAsync(WorkerFixtures.Lease, CancellationToken.None);

        Assert.Equal(LeaseFailureKind.LeaseLost, result.Error.Kind);
    }

    [Fact]
    public async Task Checkpoint_WritesAValidNode()
    {
        var result = await new CheckpointCycleNodeHandler(_leases).HandleAsync(WorkerFixtures.Checkpoint("""{"branch":"b"}"""), CancellationToken.None);

        Assert.True(result.IsSuccess);
        Assert.Equal("commit", Assert.Single(_leases.Checkpoints).NextNodeId);
    }

    [Fact]
    public async Task Checkpoint_RefusesEmptyStateText_AndWritesNothing()
    {
        var result = await new CheckpointCycleNodeHandler(_leases).HandleAsync(WorkerFixtures.Checkpoint(" "), CancellationToken.None);

        Assert.Equal(LeaseFailureKind.InvalidRequest, result.Error.Kind);
        Assert.Empty(_leases.Checkpoints);
    }

    [Fact]
    public async Task SuspendGate_ParksTheCycleAtTheGateNode()
    {
        var request = new SuspendGateRequest(WorkerFixtures.Lease, "human_gate", "{}", "https://github.com/acme/api/pull/7", null);

        var result = await new SuspendCycleGateHandler(_leases).HandleAsync(request, CancellationToken.None);

        Assert.True(result.IsSuccess);
        Assert.Equal("human_gate", Assert.Single(_leases.Suspensions).GateNodeId);
    }

    [Fact]
    public async Task SuspendGate_RefusesAMissingGateNode()
    {
        var request = new SuspendGateRequest(WorkerFixtures.Lease, " ", "{}", null, null);

        var result = await new SuspendCycleGateHandler(_leases).HandleAsync(request, CancellationToken.None);

        Assert.Equal(LeaseFailureKind.InvalidRequest, result.Error.Kind);
        Assert.Empty(_leases.Suspensions);
    }
}
