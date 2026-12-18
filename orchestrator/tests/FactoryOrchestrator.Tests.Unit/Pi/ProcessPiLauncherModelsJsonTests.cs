using System.Text.Json;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Infrastructure;
using FactoryOrchestrator.Infrastructure.Pi;
using FactoryOrchestrator.Infrastructure.ProcessBuilders;
using FactoryOrchestrator.Tests.Unit.Pi.Fakes;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;

namespace FactoryOrchestrator.Tests.Unit.Pi;

// Tracker #25, second half: ProcessPiLauncher (the one-shot/subprocess launcher used by
// PiSessionPool) still bind-mounted the hand-maintained host file
// (~/.pi/agent/models.json) after TerminalSessionFactory (the PTY/terminal launcher) was
// converged to generate it from DB-sourced role config. These tests lock the same
// convergence on this second path: a per-invocation, DB-generated registry is mounted,
// the provider key matches AgentProviderResolver's output, and a role with no provider
// configured mounts nothing rather than fabricating a registry entry.
// Env-mutating tests below (PATH override) share ProcessPiLauncherLocalStagingTests'
// PiPathMutatingTests collection to avoid racing other classes on the same global PATH var.
[Collection(nameof(PiPathMutatingTests))]
public class ProcessPiLauncherModelsJsonTests
{
    private const string Role = "architect";
    private const string DockerImage = "factory-agent:latest";

    private static ProcessPiLauncher BuildLauncher(IActiveAgentContainerRegistry? registry = null) => new(
        Options.Create(new PiConversationOptions
        {
            WorkingDirectory = "/app/factory",
            HostWorkingDirectory = "/fixed/host/factory",
            RoleDockerImages = new Dictionary<string, string> { [Role] = DockerImage },
        }),
        registry ?? new ActiveAgentContainerRegistry(),
        new FakeTerminalSessionFactory(),
        NullLogger<ProcessPiLauncher>.Instance);

    // Mirrors migration 032/034: local-llama's env_vars carry PI_PROVIDER='local', which is
    // what AgentProviderResolver.ResolvePiProvider returns for intake/architect. Using a
    // provider key that disagrees with --provider reproduces the "Unknown provider" outage.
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
            ]);
        return new AgentRoleConfig(
            Role, "Architect", "system prompt", [], "qwen3.6-35b-a3b",
            16384, 180, true, new Dictionary<string, bool>(), provider);
    }

    private static PiLaunchRequest BuildRequest(AgentRoleConfig? roleConfig) => new(
        Guid.NewGuid(), Role, "system prompt", """{"mcpServers":{}}""", "http://localhost:8080",
        Provider: roleConfig is null ? null : AgentProviderResolver.ResolvePiProvider(roleConfig),
        Model: roleConfig?.Model,
        RoleConfig: roleConfig);

    private static string GetModelsJsonHostPath(List<string> args)
    {
        var index = args.FindIndex(a => a.EndsWith(":/home/agent/.pi/agent/models.json", StringComparison.Ordinal));
        Assert.True(index >= 0, "expected a --volume mount targeting /home/agent/.pi/agent/models.json");
        return args[index]["--volume=".Length..].Split(':')[0];
    }

    [Fact]
    public void BuildProcessStartInfo_DockerMode_NeverMountsHandMaintainedHostFile()
    {
        var roleConfig = BuildRoleConfigWithProvider();
        var (psi, stagingDir) = BuildLauncher().BuildProcessStartInfoWithStagingDirForTest(BuildRequest(roleConfig));

        var userProfile = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        var handMaintainedHostFile = Path.Combine(userProfile, ".pi", "agent", "models.json");
        Assert.DoesNotContain(psi.ArgumentList, a => a.Contains(handMaintainedHostFile));
        Assert.DoesNotContain(psi.ArgumentList, a => a.Contains("/nonexistent/home"));

        if (stagingDir is not null) Directory.Delete(stagingDir, recursive: true);
    }

    [Fact]
    public void BuildProcessStartInfo_GeneratedModelsJson_UsesProviderKeyMatchingDashDashProvider()
    {
        var roleConfig = BuildRoleConfigWithProvider();
        var expectedProviderKey = AgentProviderResolver.ResolvePiProvider(roleConfig);

        var (psi, stagingDir) = BuildLauncher().BuildProcessStartInfoWithStagingDirForTest(BuildRequest(roleConfig));

        var args = psi.ArgumentList.ToList();
        var hostPath = GetModelsJsonHostPath(args);
        var json = JsonDocument.Parse(File.ReadAllText(hostPath));
        var providerKeys = json.RootElement.GetProperty("providers").EnumerateObject()
            .Select(p => p.Name).ToList();

        Assert.Equal("local", expectedProviderKey); // pins the verified DB-driven key for this role
        Assert.Contains(expectedProviderKey, providerKeys);
        Assert.Contains("--provider", args);
        Assert.Equal(expectedProviderKey, args[args.IndexOf("--provider") + 1]);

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

        var (psi, stagingDir) = BuildLauncher().BuildProcessStartInfoWithStagingDirForTest(BuildRequest(roleConfig));

        Assert.DoesNotContain(psi.ArgumentList, a => a.Contains("models.json"));
        Assert.Null(stagingDir);
    }

    [Fact]
    public void BuildProcessStartInfo_DockerMode_NullRoleConfig_MountsNothingRatherThanFabricatingRegistry()
    {
        // RoleConfig missing entirely (e.g. a caller that never resolved one) must behave
        // identically to "no provider configured" -- silently fabricating a provider entry
        // here would be a Silent Fallback that masks the caller's real bug.
        var (psi, stagingDir) = BuildLauncher().BuildProcessStartInfoWithStagingDirForTest(BuildRequest(roleConfig: null));

        Assert.DoesNotContain(psi.ArgumentList, a => a.Contains("models.json"));
        Assert.Null(stagingDir);
    }

    // Security-review finding: AppendGeneratedModelsJsonMount (via ModelsJsonStagingWriter)
    // writes the credential-bearing staging dir (containing the provider's apiKey) before the
    // "docker" process exists. ProcessHandle -- the only thing that owns cleanup afterwards --
    // is never constructed if Process.Start fails, orphaning the staging dir with the key still
    // on disk. Drives the launch through the real docker path with an empty PATH so
    // Process.Start("docker", ...) fails to resolve the executable exactly the way a missing
    // binary or docker-not-installed host would in production.
    [Fact]
    public async Task LaunchAsync_DockerProcessStartFails_CleansUpModelsJsonStagingDir()
    {
        var roleConfig = BuildRoleConfigWithProvider();
        var launcher = BuildLauncher();
        var request = BuildRequest(roleConfig);

        var before = Directory.GetDirectories(Path.GetTempPath(), "pi-models-*").ToHashSet();

        // An empty PATH string isn't reliable across OS process-spawn implementations (some
        // fall back to an implementation-defined default search path). Point PATH at a freshly
        // created, guaranteed-empty directory instead, so "docker" provably cannot resolve.
        var emptyPathDir = Path.Combine(Path.GetTempPath(), $"empty-path-{Guid.NewGuid():N}");
        Directory.CreateDirectory(emptyPathDir);
        var originalPath = Environment.GetEnvironmentVariable("PATH");
        Environment.SetEnvironmentVariable("PATH", emptyPathDir);
        try
        {
            await Assert.ThrowsAnyAsync<Exception>(() => launcher.LaunchAsync(request, CancellationToken.None));
        }
        finally
        {
            Environment.SetEnvironmentVariable("PATH", originalPath);
            Directory.Delete(emptyPathDir, recursive: true);
        }

        var after = Directory.GetDirectories(Path.GetTempPath(), "pi-models-*").ToHashSet();
        Assert.Equal(before, after); // no orphaned models.json staging dir left behind
    }
}
