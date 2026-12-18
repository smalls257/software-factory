namespace FactoryOrchestrator.Core.Execution;

/// <summary>
/// One finished node. NextNodeId is the node the walker chose to continue at (the
/// resume point if the worker dies now); null when the node was the cycle's last.
/// MetadataJson carries step evidence and the resolved model binding.
/// </summary>
public sealed record NodeCheckpointRequest(
    CycleLeaseKey Lease,
    string NodeId,
    string NodeStatus,
    string? Output,
    DateTime StartedAt,
    DateTime CompletedAt,
    string? CommitSha,
    string? MetadataJson,
    string? NextNodeId,
    string StateJson,
    string? PrUrl);

/// <summary>The walker reached a node that waits on a human; the worker has already torn down its sandbox.</summary>
public sealed record SuspendGateRequest(
    CycleLeaseKey Lease,
    string GateNodeId,
    string StateJson,
    string? PrUrl,
    string? Message);

public enum CycleOutcome { Ok, Failed }

/// <summary>
/// The walker reached END, or an unrouted node failure. OutputsJson is the declared-outputs
/// object the next cycle carries and the convergence metric reads.
/// </summary>
public sealed record CycleCompleteRequest(
    CycleLeaseKey Lease,
    CycleOutcome Outcome,
    string? Error,
    string? FailureReasonJson,
    string? TerminalNode,
    string OutputsJson,
    string? AgentOutput,
    string? PrUrl,
    int DroppedEvents,
    KeptSandbox? KeptSandbox = null);
