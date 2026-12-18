using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Infrastructure;
using FactoryOrchestrator.Infrastructure.Pi;
using FactoryOrchestrator.Infrastructure.ProcessBuilders;
using FactoryOrchestrator.Tests.Unit.Pi.Fakes;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;

namespace FactoryOrchestrator.Tests.Unit.Pi;

// Tracker #50, second half: only after liveness claim/release is proven correct (see
// ProcessPiLauncherContainerLivenessTests) is it safe to make these containers visible to
// AgentContainerStalenessSweeper at all -- that visibility is exactly what --label
// factory.agent=true grants, since ListAgentContainers filters on it. A deterministic --name
// (matching ProcessPiLauncher.BuildContainerNameForTest, the same value already claimed in the
// registry) also replaces Docker's random assignment (e.g. "beautiful_dijkstra") so these
// containers are greppable in an incident.
public sealed class ProcessPiLauncherContainerLabelTests
{
    private const string Role = "architect";
    private const string DockerImage = "factory-agent:latest";

    [Fact]
    public void BuildProcessStartInfo_DockerMode_CarriesDeterministicNameAndAgentLabel()
    {
        var projectId = Guid.NewGuid();
        var expectedName = ProcessPiLauncher.BuildContainerNameForTest(projectId, Role);
        var launcher = BuildLauncher();

        var psi = launcher.BuildProcessStartInfoForTest(BuildRequest(projectId));
        var args = psi.ArgumentList.ToList();

        Assert.Contains("--name", args);
        Assert.Equal(expectedName, args[args.IndexOf("--name") + 1]);
        Assert.Contains(ITerminalSessionFactory.ContainerLabel, args);
        Assert.Contains($"factory.role={Role}", args);
    }

    [Fact]
    public void BuildProcessStartInfo_DockerMode_CarriesTheOwnerLabelOfItsStack()
    {
        var launcher = BuildLauncher(new FakeTerminalSessionFactory { StackLabel = "factory.stack=e2e" });

        var args = launcher.BuildProcessStartInfoForTest(BuildRequest(Guid.NewGuid())).ArgumentList.ToList();

        Assert.Contains("factory.stack=e2e", args);
    }

    private static ProcessPiLauncher BuildLauncher(FakeTerminalSessionFactory? sessionFactory = null) => new(
        Options.Create(new PiConversationOptions
        {
            WorkingDirectory = "/app/factory",
            HostWorkingDirectory = "/fixed/host/factory",
            RoleDockerImages = new Dictionary<string, string> { [Role] = DockerImage },
        }),
        new ActiveAgentContainerRegistry(),
        sessionFactory ?? new FakeTerminalSessionFactory(),
        NullLogger<ProcessPiLauncher>.Instance);

    private static PiLaunchRequest BuildRequest(Guid projectId) => new(
        projectId, Role, "system prompt", """{"mcpServers":{}}""", "http://localhost:8080",
        Provider: null, Model: null, RoleConfig: null);
}
