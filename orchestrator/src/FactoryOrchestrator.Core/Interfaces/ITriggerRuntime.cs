using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Execution;

namespace FactoryOrchestrator.Core.Interfaces;

/// <summary>
/// The Trigger's concurrency slot, decided under a row lock: one transaction reads
/// triggers.runtime_json FOR UPDATE, runs the pure FiringDecider, and writes the new runtime
/// and the firing records together. Replaces the per-Trigger workflow.
/// </summary>
public interface ITriggerRuntime
{
    /// <summary>None when the Trigger no longer exists, so there is nothing left to decide for.</summary>
    Task<Maybe<FiringDecision>> ApplyAsync(Guid triggerId, FiringInput input, CancellationToken ct = default);

    /// <summary>Records the run an admitted firing started, in the firing row and the runtime. False if the firing no longer holds a slot.</summary>
    Task<bool> RecordRunStartedAsync(Guid triggerId, Guid firingId, Guid runId, CancellationToken ct = default);

    /// <summary>Admitted firings whose run was never recorded for at least <paramref name="olderThan"/> (a crash between decide and submit).</summary>
    Task<IReadOnlyList<FiringStart>> ListUnstartedAsync(TimeSpan olderThan, CancellationToken ct = default);
}
