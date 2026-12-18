namespace FactoryOrchestrator.Core.Execution;

/// <summary>
/// The lease's timing contract with the worker: it must heartbeat well inside the duration,
/// or its cycle is taken from it. A cycle is recovered at most twice before its run fails.
/// </summary>
public static class CycleLeasePolicy
{
    public static readonly TimeSpan LeaseDuration = TimeSpan.FromSeconds(90);
    public static readonly TimeSpan RecommendedHeartbeat = TimeSpan.FromSeconds(20);
    public const int MaxRecoveries = 2;
    public const string ExpiredTerminationReason = "worker_lease_expired";
}
