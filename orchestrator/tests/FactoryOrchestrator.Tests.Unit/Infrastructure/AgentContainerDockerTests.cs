using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Infrastructure.ProcessBuilders;

namespace FactoryOrchestrator.Tests.Unit.Infrastructure;

// F-22: DELETE /api/agent-containers/{name} used to run `docker rm -f <name>` on whatever name
// the caller sent, so any container on the shared daemon could be destroyed. The stub below
// answers `docker ps` with only the labeled listing, exactly as the daemon filters it.
public class AgentContainerDockerTests
{
    private const string OwnedId = "aaaaaaaaaaaa";
    private const string OwnedName = "factory-terminal-1";

    private sealed class RecordingDocker
    {
        public List<string[]> Calls { get; } = [];
        public string Run(string[] args)
        {
            Calls.Add(args);
            return args[0] == "ps"
                ? $"{OwnedId}\t{OwnedName}\tarchitect\tUp\t1 minute ago\t2024-01-15 10:30:00 -0700 PDT"
                : "";
        }
        public IEnumerable<string[]> Removals => Calls.Where(c => c[0] == "rm");
    }

    private static (AgentContainerDocker Sut, RecordingDocker Docker) Build()
    {
        var docker = new RecordingDocker();
        return (new AgentContainerDocker("factory.stack=live", docker.Run), docker);
    }

    [Theory]
    [InlineData("postgres")]
    [InlineData("--help")]
    [InlineData("")]
    [InlineData("bbbbbbbbbbbb")]
    public void Kill_RefusesAnyNameTheFactoryDidNotLaunch_AndNeverCallsRm(string name)
    {
        var (sut, docker) = Build();

        var result = sut.Kill(name);

        Assert.Equal(AgentContainerKillResult.NotOwned, result);
        Assert.Empty(docker.Removals);
    }

    [Theory]
    [InlineData(OwnedName)]
    [InlineData(OwnedId)]
    [InlineData(OwnedId + "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb")]
    public void Kill_RemovesAnOwnedContainerByResolvedId(string nameOrId)
    {
        var (sut, docker) = Build();

        var result = sut.Kill(nameOrId);

        Assert.Equal(AgentContainerKillResult.Removed, result);
        Assert.Equal(["rm", "-f", OwnedId], Assert.Single(docker.Removals));
    }

    [Fact]
    public void Kill_ResolvesThroughTheStackScopedListing()
    {
        var (sut, docker) = Build();

        sut.Kill(OwnedName);

        var listing = docker.Calls.First(c => c[0] == "ps");
        Assert.Contains("label=factory.agent=true", listing);
        Assert.Contains("label=factory.stack=live", listing);
    }

    [Fact]
    public void Kill_ReportsDockerFailureInsteadOfClaimingSuccess()
    {
        var sut = new AgentContainerDocker("factory.stack=live", _ => throw new InvalidOperationException("daemon down"));

        Assert.Equal(AgentContainerKillResult.DockerUnavailable, sut.Kill(OwnedName));
    }
}
