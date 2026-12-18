using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Execution;

namespace FactoryOrchestrator.Core.Interfaces;

/// <summary>
/// What releasing a kept sandbox did. AlreadyGone is a distinct answer so a deletion that never happened is not
/// reported as one. NotVisible is the host's honest "404": gone, or owned by an account the token cannot see.
/// </summary>
public enum SandboxRelease { Deleted, AlreadyGone, NotVisible }

/// <summary>Where a kept sandbox lives, and the one thing a person may ask of it: be deleted.</summary>
public interface IKeptSandboxHost
{
    /// <summary>The failure is the host's reason, in words fit for the person who clicked release.</summary>
    Task<Result<SandboxRelease, string>> ReleaseAsync(Guid runId, KeptSandbox kept, CancellationToken ct = default);
}
