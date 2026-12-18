using System.Text.Json;
using FactoryOrchestrator.Mcp.Tools;

namespace FactoryOrchestrator.Tests.Unit.Mcp;

public class RunToolsTests
{
    private readonly InMemoryOrchestratorApiClient _api = new();

    [Fact]
    public async Task ListRuns_ReturnsRuns_AndPassesTaskFilter()
    {
        var taskId = Guid.NewGuid().ToString();
        _api.SeedRun(taskId, "Completed");
        _api.SeedRun(Guid.NewGuid().ToString(), "Running");

        var filtered = JsonDocument.Parse(await RunTools.ListRuns(_api, taskId: taskId)).RootElement;

        Assert.Single(filtered.EnumerateArray());
        Assert.Equal(taskId, _api.LastRunTaskFilter);
    }

    [Fact]
    public async Task GetRun_ReturnsRunWhenFound_AndNotFoundMessageWhenMissing()
    {
        var runId = _api.SeedRun(Guid.NewGuid().ToString(), "Running");

        var found = JsonDocument.Parse(await RunTools.GetRun(_api, runId)).RootElement;
        var missing = await RunTools.GetRun(_api, Guid.NewGuid().ToString());

        Assert.Equal("Running", found.GetProperty("status").GetString());
        Assert.Contains("not found", missing, StringComparison.OrdinalIgnoreCase);
    }
}
