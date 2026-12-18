using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Infrastructure;
using FactoryOrchestrator.Infrastructure.ProcessBuilders;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Options;
using NSubstitute;

namespace FactoryOrchestrator.Tests.Unit.Infrastructure;

/// <summary>
/// What an agent-steered terminal container can reach: network, source mounts, privileges, credentials.
/// Kept apart from TerminalSessionFactoryTests so that file stays at its size on main.
/// </summary>
public class TerminalContainerIsolationTests
{
    private const string Role = "architect";

    private static PiConversationOptions BuildOpts() => new()
    {
        PythonExecutable = "python3",
        WorkingDirectory = "/app/factory",
        RoleDockerImages = new Dictionary<string, string> { [Role] = "factory-agent:latest" },
    };

    private static TerminalSessionFactory BuildSut(PiConversationOptions? opts = null) =>
        new(Options.Create(opts ?? BuildOpts()), Substitute.For<IMcpConfigGenerator>(), new ConfigurationBuilder().Build());

    private static List<string> DockerArgs(PiConversationOptions? opts = null) =>
        BuildSut(opts).BuildProcessStartInfo(Role, Guid.NewGuid(), 80, 24, null, null, "name")
            .Psi.ArgumentList.ToList();

    // F-09: the terminal container ran on the host network with the host's factory/ directory
    // (including factory/.env and pty_wrap.py, which the orchestrator executes as root)
    // mounted read-write. Anything the agent wrote there became code in the orchestrator.
    [Fact]
    public void BuildProcessStartInfo_DockerMode_DoesNotJoinTheHostNetwork()
    {
        var args = DockerArgs();

        Assert.DoesNotContain(args, a => a.StartsWith("--network", StringComparison.Ordinal));
        Assert.Contains("--add-host=host.docker.internal:host-gateway", args);
    }

    // Helpers must not reach the host's published ports (Studio, the APIs) through host-gateway; with a
    // helper network configured they join it and reach the orchestrator by service name instead.
    [Fact]
    public void BuildProcessStartInfo_WithHelperNetwork_JoinsItAndDropsHostGateway()
    {
        var opts = BuildOpts();
        opts.HelperNetwork = "factory-helpers";

        var args = DockerArgs(opts);

        Assert.Contains("--network=factory-helpers", args);
        Assert.DoesNotContain(args, a => a.Contains("host-gateway", StringComparison.Ordinal));
    }

    private static PiConversationOptions WithHostDirectory(string path)
    {
        var opts = BuildOpts();
        opts.HostWorkingDirectory = path;
        return opts;
    }

    [Fact]
    public void BuildProcessStartInfo_DockerMode_MountsNoHostSourceTree()
    {
        var args = DockerArgs(WithHostDirectory("/host/factory"));

        Assert.DoesNotContain(args, a => a.Contains("/pkg/factory", StringComparison.Ordinal));
        Assert.DoesNotContain(args, a => a.StartsWith("/host/factory", StringComparison.Ordinal));
    }

    [Fact]
    public void BuildProcessStartInfo_DockerMode_RunsNonRootWithoutCapabilities()
    {
        var args = DockerArgs();

        Assert.Contains("--user=agent", args);
        Assert.Contains("--cap-drop=ALL", args);
        Assert.Contains("--security-opt=no-new-privileges", args);
    }

    [Fact]
    public void BuildProcessStartInfo_DockerMode_NeverPassesTheGitHubAppPrivateKey()
    {
        Environment.SetEnvironmentVariable("GITHUB_APP_PRIVATE_KEY", "pem-body-for-test");
        try { Assert.DoesNotContain(DockerArgs(), a => a.Contains("pem-body-for-test", StringComparison.Ordinal)); }
        finally { Environment.SetEnvironmentVariable("GITHUB_APP_PRIVATE_KEY", null); }
    }
}
