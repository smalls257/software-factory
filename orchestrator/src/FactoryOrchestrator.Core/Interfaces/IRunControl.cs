using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Execution;

namespace FactoryOrchestrator.Core.Interfaces;

/// <summary>
/// The operator-facing half of the walker: enqueue a run, answer its gate, cancel it. Each
/// is one Postgres transaction with the same terminal bookkeeping as a worker-driven end.
/// </summary>
public interface IRunControl
{
    /// <summary>Writes the run (status queued) and its cycle 0 (status queued) together.</summary>
    Task StartQueuedRunAsync(NewQueuedRun run, CancellationToken ct = default);

    /// <summary>Records the verdict in the waiting cycle's state and queues it for the next free worker.</summary>
    Task<UnitResult<RunControlFailure>> ResumeGateAsync(Guid runId, GateVerdict verdict, CancellationToken ct = default);

    /// <summary>Marks the run cancelled; its worker learns on its next heartbeat. AlreadyEnded when it had finished.</summary>
    Task<Result<RunCancellation, RunControlFailure>> CancelAsync(Guid runId, string reason, CancellationToken ct = default);
}
