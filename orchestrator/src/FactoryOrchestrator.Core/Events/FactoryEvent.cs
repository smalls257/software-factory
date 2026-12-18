using System.Text.Json;

namespace FactoryOrchestrator.Core.Events;

public record FactoryEvent(
    string Type,
    string RunId,
    JsonDocument Payload,
    DateTime Timestamp);

public record EventMessage(string Id, FactoryEvent Event);

public static class EventTypes
{
    public const string RunStarted = "run.started";
    public const string RunCompleted = "run.completed";
    public const string RunFailed = "run.failed";
    public const string RunCancelled = "run.cancelled";
    public const string RunGateWaiting = "run.gate_waiting";

    public const string NodeStarted = "node.started";
    public const string NodeCompleted = "node.completed";
    public const string NodeFailed = "node.failed";
    // Parent runs reflect their child Loop run's terminal state
    // so the UI run tree shows propagated status in real time.
    public const string LifecycleNodeStateChanged = "lifecycle.node_state_changed";


    public const string GateApproved = "gate.approved";
    public const string GateRejected = "gate.rejected";

    public const string PrMerged = "pr.merged";
    public const string IssueLabeled = "issue.labeled";

    // Activity stream events
    public const string ActivityNodeStarted = "node_started";
    public const string ActivityNodeCompleted = "node_completed";
    public const string ActivityNodeFailed = "node_failed";
    public const string ActivityGateWaiting = "gate_waiting";
    public const string ActivityGateApproved = "gate_approved";
    public const string ActivityQualityPassed = "quality_passed";
    public const string ActivityQualityFailed = "quality_failed";
    public const string ActivityQualityEscalated = "quality_escalated";
    public const string ActivityPrCreated = "pr_created";
    public const string ActivityReviewRequested = "review_requested";
    public const string ActivityRevisionRequested = "revision_requested";
}

public static class Streams
{
    public const string RunEvents = "factory:run-events";
    public const string NodeEvents = "factory:node-events";
    public const string ActivityEvents = "factory:activity";

    public const string GithubEvents = "factory:github-events";
    public const string GateEvents = "factory:gate-events";
}
