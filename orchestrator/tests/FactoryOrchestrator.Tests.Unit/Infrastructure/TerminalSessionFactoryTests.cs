using System.Text.Json;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Infrastructure;
using FactoryOrchestrator.Infrastructure.ProcessBuilders;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Options;
using NSubstitute;

namespace FactoryOrchestrator.Tests.Unit.Infrastructure;

// Tracker #25: the terminal/PTY path used to bind-mount a hand-maintained host file
// (~/.pi/agent/models.json) as pi's provider registry, while the DB decided which
// provider/model pi should actually use (--provider/--model, resolved via
// AgentProviderResolver from role_config.Provider). When the two drifted, terminals
// broke with "Unknown provider" — exactly what happened this week, patched by hand-
// editing the host file. These tests lock the fix: the DB is the sole source, a
// per-session models.json is generated fresh, and the host-file mount is gone.
public class TerminalSessionFactoryTests
{
    private const string Role = "architect";
    private const string DockerImage = "factory-agent:latest";

    private static TerminalSessionFactory BuildSut(PiConversationOptions? opts = null, IMcpConfigGenerator? mcpConfig = null)
    {
        opts ??= BuildOpts();
        var config = new ConfigurationBuilder().Build();
        return new TerminalSessionFactory(Options.Create(opts), mcpConfig ?? Substitute.For<IMcpConfigGenerator>(), config);
    }

    private static TerminalSessionFactory BuildSutForStack(string? stackRole)
    {
        var settings = new Dictionary<string, string?> { ["FACTORY_STACK_ROLE"] = stackRole };
        var config = new ConfigurationBuilder().AddInMemoryCollection(settings).Build();
        return new TerminalSessionFactory(Options.Create(BuildOpts()), Substitute.For<IMcpConfigGenerator>(), config);
    }

    [Theory]
    [InlineData(null, "factory.stack=live")]
    [InlineData("", "factory.stack=live")]
    [InlineData("e2e", "factory.stack=e2e")]
    public void StackLabel_DefaultsToLiveAndTreatsEmptyAsUnset(string? role, string expected)
    {
        Assert.Equal(expected, BuildSutForStack(role).StackLabel);
    }

    [Fact]
    public void ListAndCountQueries_FilterOnTheAgentLabelAndThisStacksOwner()
    {
        var args = BuildSutForStack("e2e").BuildListArgs("{{.ID}}");

        Assert.Contains("label=factory.agent=true", args);
        Assert.Contains("label=factory.stack=e2e", args);
    }

    [Fact]
    public void BuildProcessStartInfo_DockerMode_WritesTheOwnerLabelNextToTheAgentLabel()
    {
        var sut = BuildSutForStack("e2e");

        var (psi, _) = sut.BuildProcessStartInfo(Role, Guid.NewGuid(), 80, 24, null, null, "name");

        Assert.Contains("factory.stack=e2e", psi.ArgumentList);
        Assert.Contains(ITerminalSessionFactory.ContainerLabel, psi.ArgumentList);
    }

    private static PiConversationOptions BuildOpts() => new()
    {
        PythonExecutable = "python3",
        WorkingDirectory = "/app/factory",
        RoleDockerImages = new Dictionary<string, string> { [Role] = DockerImage },
    };

    // Mirrors migration 032/034: local-llama's env_vars carry PI_PROVIDER='local', which is
    // what AgentProviderResolver.ResolvePiProvider returns for intake/architect. Using a
    // provider key that disagrees with --provider is the exact regression this ticket exists
    // to prevent, so the test asserts equality against the resolver's own output rather than
    // a hardcoded literal.
    private static AgentRoleConfig BuildRoleConfigWithProvider()
    {
        var provider = new ProviderConfig(
            Id: "local-llama",
            AgentProvider: "openai",
            EnvVars: new Dictionary<string, string>
            {
                ["PI_PROVIDER"] = "local",
                ["PI_BASE_URL"] = "http://localhost:8089",
                ["OPENAI_API_KEY"] = "local",
            },
            AvailableModels:
            [
                new ProviderModelInfo("qwen3.6-35b-a3b", 262144),
                new ProviderModelInfo("gpt-oss-120b", 131072),
            ]);
        return new AgentRoleConfig(
            Role, "Architect", "system prompt", [], "qwen3.6-35b-a3b",
            16384, 180, true, new Dictionary<string, bool>(), provider);
    }

    private static string GetModelsJsonHostPath(List<string> args)
    {
        var index = args.FindIndex(a => a.Contains(":/home/agent/.pi/agent/models.json"));
        Assert.True(index >= 0, "expected a -v mount targeting /home/agent/.pi/agent/models.json");
        return args[index].Split(':')[0];
    }

    [Fact]
    public void BuildProcessStartInfo_GeneratedModelsJson_UsesProviderKeyMatchingDashDashProvider()
    {
        var roleConfig = BuildRoleConfigWithProvider();
        var expectedProviderKey = AgentProviderResolver.ResolvePiProvider(roleConfig);

        var (psi, stagingDir) = BuildSut().BuildProcessStartInfo(
            Role, Guid.NewGuid(), 80, 24, roleConfig, project: null, containerName: null);

        var hostPath = GetModelsJsonHostPath(psi.ArgumentList.ToList());
        var json = JsonDocument.Parse(File.ReadAllText(hostPath));
        var providerKeys = json.RootElement.GetProperty("providers").EnumerateObject()
            .Select(p => p.Name).ToList();

        Assert.Equal("local", expectedProviderKey); // pins the verified DB-driven key for this role
        Assert.Contains(expectedProviderKey, providerKeys);
        if (stagingDir is not null) Directory.Delete(stagingDir, recursive: true);
    }

    [Fact]
    public void BuildProcessStartInfo_GeneratedModelsJson_CarriesDbModelsWithContextWindowPerModel()
    {
        var roleConfig = BuildRoleConfigWithProvider();

        var (psi, stagingDir) = BuildSut().BuildProcessStartInfo(
            Role, Guid.NewGuid(), 80, 24, roleConfig, project: null, containerName: null);

        var hostPath = GetModelsJsonHostPath(psi.ArgumentList.ToList());
        var json = JsonDocument.Parse(File.ReadAllText(hostPath));
        var models = json.RootElement.GetProperty("providers").GetProperty("local").GetProperty("models");

        var byId = models.EnumerateArray().ToDictionary(m => m.GetProperty("id").GetString()!);
        Assert.Equal(262144, byId["qwen3.6-35b-a3b"].GetProperty("contextWindow").GetInt32());
        Assert.Equal(131072, byId["gpt-oss-120b"].GetProperty("contextWindow").GetInt32());
        if (stagingDir is not null) Directory.Delete(stagingDir, recursive: true);
    }

    [Fact]
    public void BuildProcessStartInfo_DockerMode_NeverMountsHandMaintainedHostFile()
    {
        var roleConfig = BuildRoleConfigWithProvider();

        var (psi, stagingDir) = BuildSut().BuildProcessStartInfo(
            Role, Guid.NewGuid(), 80, 24, roleConfig, project: null, containerName: null);

        var userProfile = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        var handMaintainedHostFile = Path.Combine(userProfile, ".pi", "agent", "models.json");
        Assert.DoesNotContain(psi.ArgumentList, a => a.Contains(handMaintainedHostFile));

        var hostPath = GetModelsJsonHostPath(psi.ArgumentList.ToList());
        Assert.StartsWith(Path.GetTempPath().TrimEnd(Path.DirectorySeparatorChar), hostPath);
        if (stagingDir is not null) Directory.Delete(stagingDir, recursive: true);
    }

    [Fact]
    public void BuildProcessStartInfo_DockerMode_NoProviderConfigured_MountsNothingAndStagesNoTempDir()
    {
        // A role with no provider configured (roleConfig.Provider is null) is a legitimate
        // DB state, not a failure -- must not crash, and must not fabricate a mount.
        var roleConfig = new AgentRoleConfig(
            Role, "Architect", "system prompt", [], "",
            16384, 180, true, new Dictionary<string, bool>(), Provider: null);

        var (psi, stagingDir) = BuildSut().BuildProcessStartInfo(
            Role, Guid.NewGuid(), 80, 24, roleConfig, project: null, containerName: null);

        Assert.DoesNotContain(psi.ArgumentList, a => a.Contains("models.json"));
        Assert.Null(stagingDir);
    }

    // The local/non-Docker PTY branch (AppendLocalMcpConfig) is structurally identical to the
    // pi-conv-* staging ProcessPiLauncherLocalStagingTests locks down: mcp.json carries
    // ORCHESTRATOR_API_KEY (and, when configured, the raw GitHub App PEM) via
    // McpConfigGenerator.BuildForTerminal -- a real credential written to a shared temp dir.
    // This path was missed by 3b1d8d5b/ac7b7c8b's sweep; it must get the same owner-only
    // directory and file permissions, not a third bespoke implementation.
    [Fact]
    public void BuildProcessStartInfo_LocalMode_StagesOwnerOnlyMcpJsonDirAndFile()
    {
        var opts = BuildOpts();
        opts.RoleDockerImages.Clear(); // force the non-Docker branch
        opts.RoleModules[Role] = ["some_module"];
        var mcpConfig = Substitute.For<IMcpConfigGenerator>();
        mcpConfig.BuildForTerminal(Role, Arg.Any<string>(), useDocker: false).Returns("""{"mcpServers":{}}""");

        var (_, stagingDir) = BuildSut(opts, mcpConfig).BuildProcessStartInfo(
            Role, Guid.NewGuid(), 80, 24, roleConfig: null, project: null, containerName: null);

        try
        {
            Assert.NotNull(stagingDir);
            var piDir = Path.Combine(stagingDir!, ".pi");
            var mcpJsonPath = Path.Combine(piDir, "mcp.json");
            Assert.True(File.Exists(mcpJsonPath));

            if (OperatingSystem.IsWindows()) return;
            Assert.Equal(UnixFileMode.UserRead | UnixFileMode.UserWrite | UnixFileMode.UserExecute, File.GetUnixFileMode(stagingDir!));
            Assert.Equal(UnixFileMode.UserRead | UnixFileMode.UserWrite | UnixFileMode.UserExecute, File.GetUnixFileMode(piDir));
            Assert.Equal(UnixFileMode.UserRead | UnixFileMode.UserWrite, File.GetUnixFileMode(mcpJsonPath));
        }
        finally
        {
            if (stagingDir is not null) Directory.Delete(stagingDir, recursive: true);
        }
    }
}
