using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Core.Execution;

/// <summary>A failed run's sandbox, left for a person to take over until <see cref="ExpiresAt"/>.</summary>
public sealed record KeptSandbox(string Name, DateTimeOffset ExpiresAt)
{
    // The worker marks the sandbox before it learns how the orchestrator ends the run; only a run
    // that ended failed may keep it, so a continued loop or a completed run never records one.
    public static KeptSandbox? ForRunEnd(RunStatus finalStatus, KeptSandbox? reported) =>
        finalStatus == RunStatus.Failed ? reported : null;
}
