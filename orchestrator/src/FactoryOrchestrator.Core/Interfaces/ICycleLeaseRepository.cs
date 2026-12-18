using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Execution;

namespace FactoryOrchestrator.Core.Interfaces;

/// <summary>
/// The worker-facing half of the Postgres cycle-lease walker. Every method is one transaction:
/// a lease change, its run status, and (on completion) the task release and Trigger promotion
/// commit together or not at all.
/// </summary>
public interface ICycleLeaseRepository
{
    /// <summary>Atomically leases the oldest queued cycle (FOR UPDATE SKIP LOCKED); None when the queue is empty.</summary>
    Task<Maybe<CycleClaim>> ClaimNextAsync(string workerId, CancellationToken ct = default);

    /// <summary>Gives a just-claimed cycle straight back, without counting it as a lost lease.</summary>
    Task ReleaseClaimAsync(CycleLeaseKey lease, CancellationToken ct = default);

    Task<Result<HeartbeatResult, LeaseFailure>> HeartbeatAsync(CycleLeaseKey lease, CancellationToken ct = default);

    Task<Result<HeartbeatResult, LeaseFailure>> CheckpointAsync(NodeCheckpointRequest request, CancellationToken ct = default);

    Task<UnitResult<LeaseFailure>> SuspendAtGateAsync(SuspendGateRequest request, CancellationToken ct = default);

    /// <summary>
    /// Ends the cycle and decides, with the pure termination rules, whether the loop continues.
    /// <paramref name="pinClosureJson"/> is the closure the run is pinned to.
    /// </summary>
    Task<Result<CycleCompletion, LeaseFailure>> CompleteAsync(
        CycleCompleteRequest request, string pinClosureJson, CancellationToken ct = default);
}
