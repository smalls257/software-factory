using System.Diagnostics;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Core.Interfaces;

/// <summary>
/// Builds PTY-wrapped process start info for interactive agent sessions
/// and manages agent Docker containers. Extracted from TerminalController
/// so the controller remains a thin WebSocket transport layer.
/// </summary>
public interface ITerminalSessionFactory
{
    /// <summary>Docker label applied to every agent container so they can be enumerated/killed.</summary>
    const string ContainerLabel = "factory.agent=true";

    /// <summary>
    /// Owner label (<c>factory.stack=&lt;role&gt;</c>) written on every agent container and required
    /// by every listing. The live and browser-test stacks share one Docker daemon; without it
    /// each stack's sweep would reclaim the other's containers. A container with no owner label
    /// is never listed: its owner is unknowable, so leaving it is the only safe choice.
    /// </summary>
    string StackLabel { get; }

    (ProcessStartInfo Psi, string? StagingDir) BuildProcessStartInfo(
        string role, Guid conversationId, int cols, int rows,
        AgentRoleConfig? roleConfig, Project? project, string? containerName);

    int CountRunningAgentContainers();
    AgentContainerKillResult KillAgentContainer(string nameOrId);
    IEnumerable<AgentContainerInfo> ListAgentContainers();
}
