using FactoryOrchestrator.Application.Worker;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.Worker;

public class RecoverExpiredCycleLeasesTests
{
    private sealed class StubRecovery(LeaseRecovery result) : ICycleLeaseRecovery
    {
        public Task<LeaseRecovery> RecoverExpiredAsync(CancellationToken ct = default) => Task.FromResult(result);
    }

    private static RecoverExpiredCycleLeasesHandler Handler(LeaseRecovery result, RecordingFiringStarts starts) =>
        new(new StubRecovery(result), starts, NullLogger<RecoverExpiredCycleLeasesHandler>.Instance);

    [Fact]
    public async Task StartsTheFiringsFreedByRunsItFailed()
    {
        var starts = new RecordingFiringStarts();
        var freed = new FiringStart(Guid.NewGuid(), Guid.NewGuid());

        var recovered = await Handler(new LeaseRecovery(1, [Guid.NewGuid()], [freed]), starts).HandleAsync(CancellationToken.None);

        Assert.Equal(1, recovered.Requeued);
        Assert.Equal(freed, Assert.Single(starts.Started));
    }

    [Fact]
    public async Task WhenNothingExpired_StartsNothing()
    {
        var starts = new RecordingFiringStarts();

        var recovered = await Handler(LeaseRecovery.None, starts).HandleAsync(CancellationToken.None);

        Assert.Equal(0, recovered.Requeued);
        Assert.Empty(starts.Started);
    }
}
