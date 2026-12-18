using System.Text.Json;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Infrastructure;
using FactoryOrchestrator.Infrastructure.Pi;
using FactoryOrchestrator.Infrastructure.ProcessBuilders;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;
using NSubstitute;

namespace FactoryOrchestrator.Tests.Unit.Infrastructure;

public sealed class ConversationProcessManagerTests
{
    private static ConversationProcessManager BuildSut()
    {
        var opts = new PiConversationOptions
        {
            PythonExecutable = "python3",
            WorkingDirectory = "/app/factory",
            RoleModules = new Dictionary<string, string[]>
            {
                ["helper"] = ["factory.mcp_servers.helper_tools"],
                ["coder"] = [],
            },
        };

        var config = new ConfigurationBuilder()
            .AddInMemoryCollection(new Dictionary<string, string?> { ["OrchestratorApiKey"] = "test-api-key" })
            .Build();

        return new ConversationProcessManager(
            Options.Create(opts),
            Substitute.For<IProjectRepository>(),
            Substitute.For<ITaskRepository>(),
            Substitute.For<IConversationRepository>(),
            Substitute.For<IAgentConfigClient>(),
            new McpConfigGenerator(Options.Create(opts), config),
            Substitute.For<IPiSessionPool>(),
            NullLogger<ConversationProcessManager>.Instance);
    }

    // The remaining tool server only reads from the orchestrator. Handing it the GitHub App's
    // private key would let any agent with a shell in that container act as the App.
    [Fact]
    public void BuildMcpJson_GivesToolServersNoGitHubCredentials()
    {
        var json = BuildSut().BuildMcpJson("helper", "http://orch.test", useDocker: false);

        using var doc = JsonDocument.Parse(json);
        var env = doc.RootElement.GetProperty("mcpServers").GetProperty("helper_tools").GetProperty("env");
        Assert.False(env.TryGetProperty("GITHUB_APP_PRIVATE_KEY", out _));
        Assert.False(env.TryGetProperty("GITHUB_APP_ID", out _));
    }

    [Fact]
    public void BuildMcpJson_DoesNotInjectRetiredIntakeServer()
    {
        var json = BuildSut().BuildMcpJson("helper", "http://orch.test", useDocker: false);

        using var doc = JsonDocument.Parse(json);
        var servers = doc.RootElement.GetProperty("mcpServers");
        Assert.False(servers.TryGetProperty("intake", out _));
    }

    [Fact]
    public void BuildMcpJson_DoesNotInjectRetiredVisualizerServer()
    {
        var json = BuildSut().BuildMcpJson("coder", "http://orch.test", useDocker: false);

        using var doc = JsonDocument.Parse(json);
        var servers = doc.RootElement.GetProperty("mcpServers");
        Assert.False(servers.TryGetProperty("factory-visualizer", out _));
    }
}
