using System.Text.Json;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Tests.Unit.Tasks;

/// What API clients read back: loop params as an inline object, and no internal claim token.
public class TaskWireShapeTests
{
    [Fact]
    public void LoopParams_AreWrittenAsAnObject_NotAQuotedString()
    {
        var task = new FactoryTask { LoopRef = "build@2", LoopParamsJson = """{"branch":"main"}""" };

        using var wire = JsonDocument.Parse(JsonSerializer.Serialize(task, new JsonSerializerOptions(JsonSerializerDefaults.Web)));

        Assert.Equal("build@2", wire.RootElement.GetProperty("loopRef").GetString());
        Assert.Equal("main", wire.RootElement.GetProperty("loopParamsJson").GetProperty("branch").GetString());
    }

    [Fact]
    public void TheClaimToken_NeverReachesAClient()
    {
        var task = new FactoryTask { ClaimId = Guid.NewGuid() };

        using var wire = JsonDocument.Parse(JsonSerializer.Serialize(task, new JsonSerializerOptions(JsonSerializerDefaults.Web)));

        Assert.False(wire.RootElement.TryGetProperty("claimId", out _));
    }
}
