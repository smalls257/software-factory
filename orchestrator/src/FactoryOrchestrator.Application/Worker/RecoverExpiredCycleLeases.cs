using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Application.Worker;

/// <summary>The monitor's every-15-seconds answer to a worker that went silent.</summary>
public sealed class RecoverExpiredCycleLeasesHandler(
    ICycleLeaseRecovery recovery, IFiringStarts firingStarts, ILogger<RecoverExpiredCycleLeasesHandler> log)
{
    public async Task<LeaseRecovery> HandleAsync(CancellationToken ct)
    {
        var recovered = await recovery.RecoverExpiredAsync(ct);
        if (recovered.Requeued > 0 || recovered.FailedRunIds.Count > 0)
            log.LogWarning("Lease recovery: {Requeued} cycle(s) requeued, {Failed} run(s) failed", recovered.Requeued, recovered.FailedRunIds.Count);
        if (recovered.PendingStarts.Count > 0)
            await firingStarts.StartAsync(recovered.PendingStarts, ct);
        return recovered;
    }
}
