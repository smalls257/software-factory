namespace FactoryOrchestrator.Core.Interfaces;

/// <summary>
/// Outcome of removing an agent container. NotOwned is distinct from Removed so a request for a
/// container the factory did not create is visible to the caller instead of looking like success.
/// </summary>
public enum AgentContainerKillResult
{
    Removed,
    NotOwned,
    DockerUnavailable,
}
