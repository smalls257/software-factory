using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Core.Execution;

/// <summary>A Trigger firing the decider admitted, whose run the caller must still start.</summary>
public readonly record struct FiringStart(Guid TriggerId, Guid FiringId);

/// <summary>
/// How a finished cycle ended the loop's question. Starts are returned rather than performed
/// because cutting a pin is an HTTP call, which must not run while the completion transaction
/// holds its row locks.
/// </summary>
public abstract record CycleCompletion
{
    private CycleCompletion() { }

    public sealed record ContinuedAsNew(int NextCycle) : CycleCompletion;

    public sealed record LoopStopped(
        RunStatus FinalStatus, string Reason, IReadOnlyList<FiringStart> PendingStarts,
        bool? KeptSandboxRecorded = null) : CycleCompletion;
}

/// <summary>What expiring leases did: runs put back in the queue, runs failed, and starts to perform.</summary>
public sealed record LeaseRecovery(
    int Requeued, IReadOnlyList<Guid> FailedRunIds, IReadOnlyList<FiringStart> PendingStarts)
{
    public static LeaseRecovery None { get; } = new(0, [], []);
}
