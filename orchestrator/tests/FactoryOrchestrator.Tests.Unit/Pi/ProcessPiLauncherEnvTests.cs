using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Infrastructure;
using FactoryOrchestrator.Infrastructure.Pi;
using FactoryOrchestrator.Infrastructure.ProcessBuilders;
using FactoryOrchestrator.Tests.Unit.Pi.Fakes;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;

namespace FactoryOrchestrator.Tests.Unit.Pi;

// F-09: the helper container never needs GitHub credentials (McpConfigGenerator says so), yet
// the launcher inlined the App's PEM into `docker run` arguments, where it is visible in the
// process list and `docker inspect`. The worker mints its own tokens; the orchestrator host
// must not export its key to a helper at all.
[Collection("PiPathMutatingTests")]
public class ProcessPiLauncherEnvTests : IDisposable
{
    private const string Role = "architect";
    private const string PemMarker = "TOPSECRETKEYBODY";
    private readonly string _pemPath = Path.Combine(Path.GetTempPath(), $"app-{Guid.NewGuid():N}.pem");
    private readonly Dictionary<string, string?> _saved = new();

    public ProcessPiLauncherEnvTests()
    {
        File.WriteAllText(_pemPath, $"-----BEGIN RSA PRIVATE KEY-----\n{PemMarker}\n-----END RSA PRIVATE KEY-----\n");
        foreach (var key in new[] { "GITHUB_APP_PRIVATE_KEY", "GITHUB_APP_PRIVATE_KEY_PATH", "GITHUB_APP_ID", "GITHUB_OWNER" })
            _saved[key] = Environment.GetEnvironmentVariable(key);
        Environment.SetEnvironmentVariable("GITHUB_APP_PRIVATE_KEY", null);
        Environment.SetEnvironmentVariable("GITHUB_APP_PRIVATE_KEY_PATH", _pemPath);
        Environment.SetEnvironmentVariable("GITHUB_APP_ID", "12345");
        Environment.SetEnvironmentVariable("GITHUB_OWNER", "acme");
    }

    public void Dispose()
    {
        foreach (var (key, value) in _saved) Environment.SetEnvironmentVariable(key, value);
        File.Delete(_pemPath);
    }

    private static ProcessPiLauncher BuildLauncher() => new(
        Options.Create(new PiConversationOptions
        {
            WorkingDirectory = "/app/factory",
            RoleDockerImages = new Dictionary<string, string> { [Role] = "factory-agent:latest" },
        }),
        new ActiveAgentContainerRegistry(), new FakeTerminalSessionFactory(), NullLogger<ProcessPiLauncher>.Instance);

    private static PiLaunchRequest BuildRequest(string apiKey) => new(
        Guid.NewGuid(), Role, "system prompt", """{"mcpServers":{}}""", "http://localhost:8080",
        Provider: "hosted", Model: "m", RoleConfig: BuildRoleConfig(apiKey));

    private static AgentRoleConfig BuildRoleConfig(string apiKey) => new(
        Role, "Architect", "p", [], "m", 1, 1, true, new Dictionary<string, bool>(),
        new ProviderConfig("hosted", "hosted_engine", new Dictionary<string, string>
        {
            ["PI_BASE_URL"] = "http://llm.test", ["MODEL_API_KEY"] = apiKey,
        }, [new ProviderModelInfo("m", 1)]));

    [Fact]
    public void PiLauncherDockerArgs_NeverContainPrivateKey()
    {
        var (psi, staging) = BuildLauncher().BuildProcessStartInfoWithStagingDirForTest(BuildRequest("local"));
        try
        {
            Assert.DoesNotContain(psi.ArgumentList, a => a.Contains("BEGIN") || a.Contains(PemMarker));
            Assert.DoesNotContain(psi.ArgumentList, a => a.Contains("GITHUB_APP_PRIVATE_KEY"));
        }
        finally { if (staging is not null) Directory.Delete(staging, recursive: true); }
    }

    [Fact]
    public void PiLauncher_RefusesProviderKeyedByASecretRef()
    {
        var launcher = BuildLauncher();

        var ex = Assert.Throws<InvalidOperationException>(
            () => launcher.BuildProcessStartInfoWithStagingDirForTest(BuildRequest("secret://model_api_key")));

        Assert.Contains("model_api_key", ex.Message);
        Assert.Contains("held by workers", ex.Message);
    }
}
