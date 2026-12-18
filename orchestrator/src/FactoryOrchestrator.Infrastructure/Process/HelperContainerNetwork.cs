namespace FactoryOrchestrator.Infrastructure;

/// <summary>
/// Decides how a helper container reaches the orchestrator. host-gateway puts every port the host
/// publishes (Studio, the APIs) in reach of agent-steered code, so a deployment names a dedicated
/// network instead and helpers address the orchestrator by service name there.
/// </summary>
public static class HelperContainerNetwork
{
    public static void AddArgs(ICollection<string> dockerArgs, PiConversationOptions options)
    {
        if (string.IsNullOrWhiteSpace(options.HelperNetwork))
        {
            dockerArgs.Add("--add-host=host.docker.internal:host-gateway");
            return;
        }
        dockerArgs.Add($"--network={options.HelperNetwork}");
    }
}
