using System.Diagnostics;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Tests.Unit.Pi.Fakes;

/// <summary>
/// Test double for ITerminalSessionFactory. ProcessPiLauncher only needs
/// KillAgentContainer (I2: pre-launch reclaim of a leaked container holding this
/// launch's deterministic name) -- the other members exist solely to satisfy the
/// interface and are never exercised through this seam, so they return inert
/// defaults rather than real process/docker behavior. Using the real
/// TerminalSessionFactory here would shell out to `docker rm -f`, which is exactly
/// the un-unit-testable I/O this fake exists to avoid (Buffer: the launcher's own
/// tests must not depend on a docker daemon).
/// </summary>
public sealed class FakeTerminalSessionFactory : ITerminalSessionFactory
{
    public List<string> KilledContainers { get; } = [];

    public string StackLabel { get; init; } = "factory.stack=live";

    public AgentContainerKillResult KillAgentContainer(string nameOrId)
    {
        KilledContainers.Add(nameOrId);
        return AgentContainerKillResult.Removed;
    }

    public (ProcessStartInfo Psi, string? StagingDir) BuildProcessStartInfo(
        string role, Guid conversationId, int cols, int rows,
        AgentRoleConfig? roleConfig, Project? project, string? containerName) =>
        throw new NotSupportedException("FakeTerminalSessionFactory is scoped to KillAgentContainer only");

    public int CountRunningAgentContainers() => 0;

    public IEnumerable<AgentContainerInfo> ListAgentContainers() => [];
}
