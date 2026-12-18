using FactoryOrchestrator.Core.Execution;

namespace FactoryOrchestrator.Core.Interfaces;

/// <summary>The monitor's half of the lease: what happens to cycles whose worker went silent.</summary>
public interface ICycleLeaseRecovery
{
    /// <summary>
    /// Requeues each expired running cycle that has been recovered fewer than twice, keeping its
    /// checkpoint so a healthy worker resumes after the last finished node; fails the rest with
    /// termination reason worker_lease_expired and releases their task and Trigger slot atomically.
    /// </summary>
    Task<LeaseRecovery> RecoverExpiredAsync(CancellationToken ct = default);
}
