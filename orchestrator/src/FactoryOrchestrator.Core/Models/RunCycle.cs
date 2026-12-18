using System.Text.Json.Serialization;

namespace FactoryOrchestrator.Core.Models;

/// <summary>
/// One pass of a run: both the durable record of the pass and the lease-held execution cursor
/// a worker walks (run_cycles).
/// </summary>
/// <param name="Status">queued | running | waiting_gate | ok | failed | cancelled.</param>
/// <param name="TerminationReason">
/// A bounded token: completed, converged:&lt;metric&gt;, max_cycles_reached, cycle_crashed, cycle_failed,
/// worker_lease_expired. Free text belongs in <paramref name="Error"/>; keeping the two apart
/// is the point of the table, because a consumer that groups by a free-text column gets a
/// category per failure sentence.
/// </param>
/// <param name="CurrentNodeId">Null until the first node checkpoint; the node a resume starts at.</param>
/// <param name="StateJson">The checkpointed state, the carry in, and the gate decision once one lands.</param>
/// <param name="NodeSequence">JSON array of the node ids this cycle has completed, in order.</param>
/// <param name="LeaseToken">The holder's credential, never part of an API response.</param>
public sealed record RunCycle(
    Guid RunId,
    int CycleNumber,
    string Status,
    string? TerminationReason,
    string? Error,
    string? TerminalNode,
    string? ConvergenceMetric,
    double? ConvergenceValue,
    int DroppedEvents,
    DateTime StartedAt,
    DateTime? CompletedAt,
    string? CurrentNodeId,
    string? StateJson,
    string NodeSequence,
    string? LeaseOwner,
    [property: JsonIgnore] Guid? LeaseToken,
    DateTime? LeaseExpiresAt,
    int LeaseAttempts);
