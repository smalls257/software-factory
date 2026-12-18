using System.Net.Http.Json;
using System.Text.Json;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure.Persistence;
using FactoryOrchestrator.Tests.Integration.Fakes;

namespace FactoryOrchestrator.Tests.Integration;

// Run.Status is never persisted: a fetched row reads Running until it is derived. The run tree
// served every node unenriched, so an ended node showed Running. It derives each node's status
// as the run get/list endpoints do.
public sealed class RunTreeStatusTests(PostgresFixture pg) : IClassFixture<PostgresFixture>
{
    [Fact]
    public async Task TheRunTree_ShowsEachNodesRealStatus()
    {
        var (rootId, failedChildId, openChildId) = await SeedTreeAsync();
        await using var app = pg.StartApi();

        var tree = await PostgresFixture.CreateAuthenticatedClient(app).GetFromJsonAsync<JsonElement>($"/api/runs/{rootId}/tree");

        var statuses = Flatten(tree).ToDictionary(n => n.GetProperty("run").GetProperty("id").GetGuid(),
            n => n.GetProperty("run").GetProperty("status").GetString());
        Assert.Equal("Completed", statuses[rootId]);
        Assert.Equal("Failed", statuses[failedChildId]);
        Assert.Equal("Running", statuses[openChildId]);
    }

    private static IEnumerable<JsonElement> Flatten(JsonElement node) =>
        new[] { node }.Concat(node.GetProperty("children").EnumerateArray().SelectMany(Flatten));

    // A completed root with a failed child and an open child.
    private async Task<(Guid Root, Guid FailedChild, Guid OpenChild)> SeedTreeAsync()
    {
        var task = await new TaskRepository(pg.DataSource).CreateAsync(new FactoryTask
        {
            Title = "t", Description = "d", Repo = "me/app", LoopRef = "sf-acceptance@4", Status = FactoryTaskStatus.Running,
        });
        var root = await RunAsync(task.Id, parent: null, end: true, error: null);
        var failed = await RunAsync(task.Id, root, end: true, error: "node failed");
        var open = await RunAsync(task.Id, root, end: false, error: null);
        return (root, failed, open);
    }

    private async Task<Guid> RunAsync(Guid taskId, Guid? parent, bool end, string? error)
    {
        return await TestRunSeed.InsertRunAsync(
            pg.DataSource, taskId, parentRunId: parent,
            completedAt: end ? DateTime.UtcNow : null, error: error);
    }
}
