namespace FactoryOrchestrator.Infrastructure;

/// <summary>Configuration for PI-based conversation agents (the Workbench Copilot and the Terminal).</summary>
public class PiConversationOptions
{
    public string PythonExecutable { get; set; } = "python";
    public string? WorkingDirectory { get; set; }

    /// <summary>Directory that contains the recipe YAML files.</summary>
    public string RecipesDirectory { get; set; } = "factory/recipes";

    /// <summary>Role → Python MCP module names to load as stdio extensions via .pi/mcp.json.</summary>
    public Dictionary<string, string[]> RoleModules { get; set; } = new();

    /// <summary>Maps role name to recipe file stem (without .yaml).</summary>
    public Dictionary<string, string> RoleRecipeFiles { get; set; } = new();

    /// <summary>Host filesystem path to the factory working directory (used for Docker volume mounts).</summary>
    public string? HostWorkingDirectory { get; set; }

    /// <summary>Optional Docker image per role. When set, PI runs inside a container.</summary>
    public Dictionary<string, string> RoleDockerImages { get; set; } = new();

    /// <summary>Maximum number of agent Docker containers that may run concurrently.</summary>
    public int MaxConcurrentAgentContainers { get; set; } = 5;

    /// <summary>Extra host entries for agent containers via --add-host.</summary>
    public List<string> ExtraHosts { get; set; } = new();

    /// <summary>
    /// Docker network helper containers join. Unset keeps the host-gateway route to host-published ports
    /// (single-machine dev); set it in compose so helpers reach only the orchestrator, by service name.
    /// </summary>
    public string? HelperNetwork { get; set; }

    public string PiExecutable { get; set; } = "pi";
}
