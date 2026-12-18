using System.Text.Json;
using FactoryOrchestrator.Mcp.Services;
using FactoryOrchestrator.Mcp.Tools;

namespace FactoryOrchestrator.Tests.Unit.Mcp;

public class TaskToolsTests
{
    private readonly InMemoryOrchestratorApiClient _api = new();

    [Fact]
    public async Task ListTasks_ReturnsTasks_AndPassesStatusFilter()
    {
        _api.SeedTask("t1", "Running");
        _api.SeedTask("t2", "Queued");

        var runningOnly = JsonDocument.Parse(await TaskTools.ListTasks(_api, status: "Running")).RootElement;

        Assert.Single(runningOnly.EnumerateArray());
        Assert.Equal("Running", _api.LastListStatusFilter);
    }

    [Fact]
    public async Task GetTask_ReturnsTaskWhenFound_AndNotFoundMessageWhenMissing()
    {
        var id = _api.SeedTask("Found", "Queued");

        var found = JsonDocument.Parse(await TaskTools.GetTask(_api, id)).RootElement;
        var missing = await TaskTools.GetTask(_api, Guid.NewGuid().ToString());

        Assert.Equal("Found", found.GetProperty("title").GetString());
        Assert.Contains("not found", missing, StringComparison.OrdinalIgnoreCase);
    }

    [Fact]
    public async Task CreateTask_SendsLoopRefAndLoopParamsToTheApi()
    {
        var result = await TaskTools.CreateTask(
            _api, "owner/repo", "Fix bug", "sf-acceptance@4", """{"branch":"main"}""", "Bug", "Build");

        var returned = JsonDocument.Parse(result).RootElement;
        Assert.Equal("owner/repo", returned.GetProperty("repo").GetString());
        Assert.Equal(new NewTask("owner/repo", "Fix bug", "sf-acceptance@4", """{"branch":"main"}""", "Bug", "Build"),
            _api.CreatedTasks.Single());
    }

    [Fact]
    public async Task CancelTask_ReportsOutcome()
    {
        var id = _api.SeedTask("t1", "Queued");

        Assert.Contains("cancelled", await TaskTools.CancelTask(_api, id), StringComparison.OrdinalIgnoreCase);
        Assert.Contains("Failed", await TaskTools.CancelTask(_api, Guid.NewGuid().ToString()));
    }
}
