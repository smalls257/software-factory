using System.Text.Json;
using FactoryOrchestrator.Infrastructure;
using FactoryOrchestrator.Infrastructure.ProcessBuilders;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Options;

namespace FactoryOrchestrator.Tests.Unit.HelperEnv;

// Helper containers run agent-steered code and the config is visible in `docker inspect`, so it must
// carry a read-only per-session token, never the machine key that opens the worker routes.
public class McpConfigGeneratorCredentialTests
{
    private const string MachineKey = "machine-key-do-not-leak";

    private static string BuildConfig()
    {
        var options = new PiConversationOptions { RoleModules = { ["helper"] = ["factory.mcp_servers.helper_tools"] } };
        var configuration = new ConfigurationBuilder()
            .AddInMemoryCollection(new Dictionary<string, string?> { ["OrchestratorApiKey"] = MachineKey }).Build();
        return new McpConfigGenerator(Options.Create(options), configuration)
            .BuildForTerminal("helper", "http://orchestrator:8080", useDocker: true);
    }

    [Fact]
    public void HelperConfig_NeverContainsTheMachineKey() =>
        Assert.DoesNotContain(MachineKey, BuildConfig());

    [Fact]
    public void HelperConfig_CarriesAVerifiableToolToken()
    {
        var env = JsonDocument.Parse(BuildConfig()).RootElement
            .GetProperty("mcpServers").EnumerateObject().First().Value.GetProperty("env");
        var token = env.GetProperty("ORCHESTRATOR_TOOL_TOKEN").GetString()!;
        Assert.True(ToolSessionToken.IsValid(MachineKey, token, DateTimeOffset.UtcNow));
        Assert.False(env.TryGetProperty("ORCHESTRATOR_API_KEY", out _));
    }
}
