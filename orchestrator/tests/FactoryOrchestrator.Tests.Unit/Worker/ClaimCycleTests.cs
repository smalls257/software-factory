using CSharpFunctionalExtensions;
using FactoryOrchestrator.Application.Worker;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.Worker;

public class ClaimCycleTests
{
    private readonly StubLeaseRepository _leases = new();
    private readonly StubPinSource _pins = new();

    private ClaimCycleHandler Handler => new(_leases, _pins, new StubAgentConfig(), NullLogger<ClaimCycleHandler>.Instance);

    [Fact]
    public async Task WhenNothingIsQueued_ReturnsNone()
    {
        var claimed = await Handler.HandleAsync("worker-1", CancellationToken.None);

        Assert.True(claimed.HasNoValue);
    }

    [Fact]
    public async Task WhenACycleIsQueued_HandsBackThePinAndEveryRolesSettings()
    {
        _leases.NextClaim = WorkerFixtures.Claim();

        var claimed = await Handler.HandleAsync("worker-1", CancellationToken.None);

        Assert.Equal(WorkerFixtures.Token, claimed.Value.Claim.LeaseToken);
        Assert.Equal("hash-1", claimed.Value.Pin.ContentHash);
        Assert.Equal(["coder", "reviewer"], claimed.Value.AgentConfig.Select(r => r.Role));
    }

    [Fact]
    public async Task WhenThePinCannotBeFetched_GivesTheLeaseBackInsteadOfLettingItExpire()
    {
        _leases.NextClaim = WorkerFixtures.Claim();
        _pins.Throws = new HttpRequestException("context-service down");

        await Assert.ThrowsAsync<HttpRequestException>(() => Handler.HandleAsync("worker-1", CancellationToken.None));

        Assert.Equal(WorkerFixtures.Lease, Assert.Single(_leases.Released));
    }
}
