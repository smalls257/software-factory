using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Execution;

namespace FactoryOrchestrator.Core.Interfaces;

/// <summary>The record of the sandbox a failed run left behind, kept apart from the run repository so releasing it touches only these two columns.</summary>
public interface IKeptSandboxStore
{
    Task<Maybe<KeptSandbox>> FindAsync(Guid runId, CancellationToken ct = default);

    /// <summary>Forgets the sandbox only while the run still names it, so a repeated release is harmless.</summary>
    Task ClearAsync(Guid runId, string name, CancellationToken ct = default);
}
