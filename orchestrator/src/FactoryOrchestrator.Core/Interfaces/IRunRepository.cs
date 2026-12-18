using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Core.Interfaces;

/// <summary>
/// Reads of runs and their steps/cycles, plus the few writes that are not a cycle transition.
/// Creating, ending, cancelling and gating a run are transactions on the cycle walker
/// (<see cref="IRunControl"/>, <see cref="ICycleLeaseRepository"/>); none is reachable here, so
/// the persisted runs.status can only change together with its cycle, task and Trigger slot.
/// </summary>
public interface IRunRepository
{
    Task<Maybe<Run>> GetByIdAsync(Guid id, CancellationToken ct = default);
    Task<IReadOnlyList<Run>> ListAsync(Guid? taskId = null, CancellationToken ct = default);
    Task<(IReadOnlyList<Run> Items, int Total)> ListPagedAsync(
        Guid? taskId = null,
        RunStatus? status = null,
        int limit = 25,
        int offset = 0,
        Guid? projectId = null,
        string? loopRef = null,
        string? search = null,
        CancellationToken ct = default);
    /// <summary>Runs in <paramref name="status"/>, oldest first; the monitor's view of waiting_gate runs.</summary>
    Task<IReadOnlyList<Run>> ListByStatusAsync(RunStatus status, CancellationToken ct = default);
    Task<RunStep> AddStepAsync(RunStep step, CancellationToken ct = default);
    Task UpdateStepAsync(RunStep step, CancellationToken ct = default);
    Task<Maybe<RunStep>> GetStepAsync(Guid stepId, CancellationToken ct = default);
    Task<IReadOnlyList<RunStep>> ListStepsAsync(Guid runId, CancellationToken ct = default);
    /// <summary>Touches only pr_url (ORCH-RUNS-R001: no whole-row write). False when no row matched.</summary>
    Task<bool> SetPrUrlAsync(Guid runId, string? prUrl, CancellationToken ct = default);
    Task<Maybe<Run>> FindByPrUrlAsync(string prUrl, CancellationToken ct = default);
    Task<IReadOnlyList<Run>> ListChildrenAsync(Guid parentRunId, CancellationToken ct = default);
    Task<RunTreeNode?> GetTreeAsync(Guid runId, CancellationToken ct = default);
    /// <summary>Every cycle recorded for a run, ordered by cycle_number.</summary>
    Task<IReadOnlyList<RunCycle>> GetCyclesAsync(Guid runId, CancellationToken ct = default);
}
