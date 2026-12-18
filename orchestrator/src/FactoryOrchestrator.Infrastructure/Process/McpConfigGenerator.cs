using System.Text.Json;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Infrastructure;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Options;

namespace FactoryOrchestrator.Infrastructure.ProcessBuilders;

public sealed class McpConfigGenerator(
    IOptions<PiConversationOptions> options,
    IConfiguration configuration) : IMcpConfigGenerator
{
    private readonly PiConversationOptions _opts = options.Value;
    private readonly IConfiguration _configuration = configuration;

    // Entry point for ConversationProcessManager (uses "python" / "/pkg")
    public string BuildForConversation(string role, string orchestratorUrl, bool useDocker)
        => Build(role, orchestratorUrl, useDocker,
            dockerPython: "python",
            dockerPythonPath: "/pkg");

    // Entry point for TerminalController (uses "/usr/local/bin/python" / "/opt/factory_pkg")
    public string BuildForTerminal(string role, string orchestratorUrl, bool useDocker)
        => Build(role, orchestratorUrl, useDocker,
            dockerPython: "/usr/local/bin/python",
            dockerPythonPath: "/opt/factory_pkg");

    private string Build(
        string role, string orchestratorUrl, bool useDocker,
        string dockerPython, string dockerPythonPath)
    {
        var effectiveUrl = useDocker
            ? orchestratorUrl.Replace("localhost", "host.docker.internal")
                             .Replace("127.0.0.1", "host.docker.internal")
            : orchestratorUrl;
        var pythonCmd = useDocker ? dockerPython : _opts.PythonExecutable;
        var pythonPath = useDocker
            ? dockerPythonPath
            : Path.GetFullPath(Path.Combine(_opts.WorkingDirectory ?? ".", ".."));

        var servers = BuildServers(role, pythonCmd, effectiveUrl, pythonPath, useDocker);
        // toolPrefix "none" keeps tool names as-is; directTools exposes full schemas.
        // NOTE: pi-mcp-adapter requires camelCase (mcpServers, not mcp_servers).
        return JsonSerializer.Serialize(new
        {
            settings = new { toolPrefix = "none", directTools = true },
            mcpServers = servers,
        });
    }

    private Dictionary<string, object> BuildServers(
        string role, string pythonCmd, string orchestratorUrl, string pythonPath, bool useDocker)
    {
        var servers = new Dictionary<string, object>();
        if (!_opts.RoleModules.TryGetValue(role, out var modules)) return servers;
        foreach (var mod in modules)
        {
            var serverName = mod.Split('.').Last();
            servers[serverName] = new
            {
                command = pythonCmd,
                args = new[] { "-m", mod },
                env = BuildEnv(orchestratorUrl, pythonPath, useDocker),
            };
        }
        return servers;
    }

    private Dictionary<string, string> BuildEnv(string orchestratorUrl, string pythonPath, bool useDocker)
    {
        // Every tool call goes back to the orchestrator and needs a credential, but the helper runs
        // agent-steered code, so it gets a read-only expiring token, never the machine key.
        // No GitHub credentials: the tool servers only read from the orchestrator.
        var machineKey = _configuration["OrchestratorApiKey"]
            ?? throw new InvalidOperationException("OrchestratorApiKey is not configured");
        return new Dictionary<string, string>
        {
            ["ORCHESTRATOR_URL"] = orchestratorUrl,
            ["ORCHESTRATOR_TOOL_TOKEN"] = ToolSessionToken.Issue(machineKey, DateTimeOffset.UtcNow),
            ["PYTHONPATH"] = pythonPath,
        };
    }
}
