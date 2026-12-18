using FactoryOrchestrator.Api.Controllers;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Options;

namespace FactoryOrchestrator.Tests.Unit.Api;

// F-22: the endpoint must say so when the name is not a factory container, not report "killed".
public class AgentContainersControllerKillTests
{
    private sealed class ScriptedFactory(AgentContainerKillResult result) : ITerminalSessionFactory
    {
        public string StackLabel => "factory.stack=live";
        public AgentContainerKillResult KillAgentContainer(string nameOrId) => result;
        public int CountRunningAgentContainers() => 0;
        public IEnumerable<AgentContainerInfo> ListAgentContainers() => [];
        public (System.Diagnostics.ProcessStartInfo Psi, string? StagingDir) BuildProcessStartInfo(
            string role, Guid conversationId, int cols, int rows,
            AgentRoleConfig? roleConfig,
            Project? project, string? containerName) =>
            throw new NotSupportedException();
    }

    private static IActionResult Kill(AgentContainerKillResult result) =>
        new AgentContainersController(
            new ScriptedFactory(result), Options.Create(new PiConversationOptions())).Kill("postgres");

    [Fact]
    public void Kill_AnUnownedName_Is404NotKilled() =>
        Assert.IsType<NotFoundObjectResult>(Kill(AgentContainerKillResult.NotOwned));

    [Fact]
    public void Kill_AnOwnedName_IsOk() =>
        Assert.IsType<OkObjectResult>(Kill(AgentContainerKillResult.Removed));

    [Fact]
    public void Kill_WithDockerDown_Is503() =>
        Assert.Equal(503, Assert.IsType<ObjectResult>(Kill(AgentContainerKillResult.DockerUnavailable)).StatusCode);
}
