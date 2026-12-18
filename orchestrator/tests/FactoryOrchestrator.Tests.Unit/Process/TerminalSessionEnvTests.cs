using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Infrastructure;
using FactoryOrchestrator.Infrastructure.ProcessBuilders;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Options;
using NSubstitute;

namespace FactoryOrchestrator.Tests.Unit.HelperEnv;

// F-09 and H1 on the PTY path: the terminal container never receives the GitHub App key, and a
// provider whose key is a worker-held secret is refused rather than handed over as a literal.
[Collection("PiPathMutatingTests")]
public class TerminalSessionEnvTests : IDisposable
{
    private const string Role = "architect";
    private readonly string _pemPath = Path.Combine(Path.GetTempPath(), $"term-{Guid.NewGuid():N}.pem");
    private readonly Dictionary<string, string?> _saved = new();

    public TerminalSessionEnvTests()
    {
        File.WriteAllText(_pemPath, "-----BEGIN RSA PRIVATE KEY-----\nBODY\n-----END RSA PRIVATE KEY-----\n");
        foreach (var key in new[] { "GITHUB_APP_PRIVATE_KEY", "GITHUB_APP_PRIVATE_KEY_PATH" })
            _saved[key] = Environment.GetEnvironmentVariable(key);
        Environment.SetEnvironmentVariable("GITHUB_APP_PRIVATE_KEY", null);
        Environment.SetEnvironmentVariable("GITHUB_APP_PRIVATE_KEY_PATH", _pemPath);
    }

    public void Dispose()
    {
        foreach (var (key, value) in _saved) Environment.SetEnvironmentVariable(key, value);
        File.Delete(_pemPath);
    }

    private static TerminalSessionFactory BuildSut() => new(
        Options.Create(new PiConversationOptions
        {
            PythonExecutable = "python3", WorkingDirectory = "/app/factory",
            RoleDockerImages = new Dictionary<string, string> { [Role] = "factory-agent:latest" },
        }),
        Substitute.For<IMcpConfigGenerator>(), new ConfigurationBuilder().Build());

    private static AgentRoleConfig RoleConfig(string apiKey) => new(
        Role, "Architect", "p", [], "m", 1, 1, true, new Dictionary<string, bool>(),
        new ProviderConfig("hosted", "hosted_engine", new Dictionary<string, string>
        {
            ["PI_BASE_URL"] = "http://llm.test", ["MODEL_API_KEY"] = apiKey,
        }, [new ProviderModelInfo("m", 1)]));

    [Fact]
    public void TerminalDockerArgs_NeverContainPrivateKey()
    {
        var (psi, staging) = BuildSut().BuildProcessStartInfo(
            Role, Guid.NewGuid(), 80, 24, RoleConfig("local"), null, "name");
        try
        {
            Assert.DoesNotContain(psi.ArgumentList, a => a.Contains("BEGIN"));
            Assert.DoesNotContain(psi.ArgumentList, a => a.Contains("GITHUB_APP_PRIVATE_KEY"));
        }
        finally { if (staging is not null) Directory.Delete(staging, recursive: true); }
    }

    [Fact]
    public void Terminal_RefusesProviderKeyedByASecretRef()
    {
        var ex = Assert.Throws<InvalidOperationException>(() => BuildSut().BuildProcessStartInfo(
            Role, Guid.NewGuid(), 80, 24, RoleConfig("secret://model_api_key"), null, "name"));

        Assert.Contains("model_api_key", ex.Message);
    }
}
