using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Core.Execution;

/// <summary>A human's answer to a gate, written into the cycle's state for the resuming worker.</summary>
public sealed record GateVerdict(bool Approved, string? Reason, string DecidedBy);

public enum RunControlFailureKind { RunNotFound, NotWaitingForGate, AlreadyEnded }

public sealed record RunControlFailure(RunControlFailureKind Kind, string Detail);

/// <summary>
/// A run to enqueue. StartNode, when set, is where cycle 0 begins (a rewind resumes mid-graph);
/// otherwise the worker starts at the closure's entry node.
/// </summary>
public sealed record NewQueuedRun(
    Guid RunId,
    Guid TaskId,
    Guid? ClaimId,
    Guid PinId,
    string PinContentHash,
    Guid? RewoundFromRunId = null,
    string? RewindToSha = null,
    string? StartNode = null,
    Guid? ParentRunId = null);

/// <summary>What a cancel released: the task it freed and Trigger firings it may now admit.</summary>
public sealed record RunCancellation(Guid TaskId, IReadOnlyList<FiringStart> PendingStarts);
