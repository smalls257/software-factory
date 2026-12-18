namespace FactoryOrchestrator.Core.Execution;

/// <summary>Names one held lease: the cycle and the token only its holder knows.</summary>
public readonly record struct CycleLeaseKey(Guid RunId, int CycleNumber, Guid LeaseToken);

public enum LeaseFailureKind
{
    /// <summary>No such cycle, or it is not leased to anyone.</summary>
    CycleNotFound,
    /// <summary>The token no longer matches: the lease expired and was recovered or re-claimed.</summary>
    LeaseLost,
    /// <summary>The run was cancelled or otherwise ended while the worker held the cycle; the worker should stop.</summary>
    RunEnded,
    /// <summary>The request body is malformed (not a JSON object, or a required field is empty).</summary>
    InvalidRequest,
}

public sealed record LeaseFailure(LeaseFailureKind Kind, string Detail);

/// <summary>
/// Returned by every call that renews the lease. CancelRequested is how a cancel reaches a
/// worker that only ever dials out: it learns of it on its next heartbeat or checkpoint.
/// </summary>
public sealed record HeartbeatResult(bool CancelRequested, DateTime LeaseExpiresAt);
