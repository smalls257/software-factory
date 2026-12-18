using System.Net;
using System.Net.Http.Json;
using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Tests.Integration.Fakes;
using Microsoft.Extensions.DependencyInjection;

namespace FactoryOrchestrator.Tests.Integration;

/// <summary>
/// Covers GET /api/runs/{id}/pr-summary — the live GitHub read that backs the
/// Artifacts panel's PR diff stats. The defect this closes: those counts used
/// to be hardcoded to 0 in the frontend regardless of what the PR actually
/// contained, so a real PR and an unfetched one looked identical.
/// </summary>
[Collection("Integration")]
public class PrSummaryEndpointTests(OrchestratorFixture fixture)
    : IClassFixture<OrchestratorFixture>, IAsyncLifetime
{
    private readonly HttpClient _client = fixture.CreateAuthenticatedClient();
    private readonly FakeTaskRunStarter _executor =
        fixture.Factory.Services.GetRequiredService<FakeTaskRunStarter>();
    private readonly FakeGitHubPrService _gitHubPr =
        fixture.Factory.Services.GetRequiredService<FakeGitHubPrService>();

    public Task InitializeAsync() { _executor.ClearBehaviors(); return Task.CompletedTask; }
    public Task DisposeAsync() => Task.CompletedTask;

    private static string UniqueRepo() => $"test/repo-{Guid.NewGuid():N}";

    private async Task<FactoryTask> CreateTaskAsync()
    {
        var response = await _client.PostAsJsonAsync("/api/tasks", new
        {
            Description = "Add endpoint",
            Repo = UniqueRepo(),
            LoopRef = "sf-acceptance@4",
        });
        response.EnsureSuccessStatusCode();
        return (await response.Content.ReadFromJsonAsync<FactoryTask>(TestJson.Options))!;
    }

    private async Task<Run> WaitForRunAsync(Guid taskId, int maxAttempts = 30, int delayMs = 200)
    {
        for (var i = 0; i < maxAttempts; i++)
        {
            await Task.Delay(delayMs);
            var r = await _client.GetAsync($"/api/runs?taskId={taskId}");
            var runs = (await r.Content.ReadFromJsonAsync<PagedRuns>(TestJson.Options))!;
            if (runs.Items.Count > 0) return runs.Items[0];
        }
        throw new TimeoutException($"No run found for task {taskId}");
    }

    [Fact]
    public async Task GetPrSummary_Returns404_WhenRunDoesNotExist()
    {
        var response = await _client.GetAsync($"/api/runs/{Guid.NewGuid()}/pr-summary");

        Assert.Equal(HttpStatusCode.NotFound, response.StatusCode);
    }

    [Fact]
    public async Task GetPrSummary_ReturnsNull_WhenRunHasNoPrYet()
    {
        // A long delay keeps the run Running (and PrUrl null) for the test's duration.
        _executor.Enqueue(new RunBehavior(DelayMs: 3000));
        var task = await CreateTaskAsync();
        var run = await WaitForRunAsync(task.Id);

        var response = await _client.GetAsync($"/api/runs/{run.Id}/pr-summary");

        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        var body = await response.Content.ReadAsStringAsync();
        Assert.Equal("null", body.Trim());
    }

    [Fact]
    public async Task GetPrSummary_ReturnsMeasuredCounts_WhenGitHubHasThePr()
    {
        // A long delay keeps the run Running (and PrUrl null) for the test's duration.
        _executor.Enqueue(new RunBehavior(DelayMs: 3000));
        var task = await CreateTaskAsync();
        var run = await WaitForRunAsync(task.Id);

        var repo = task.Repo;
        const int prNumber = 42;
        var prUrl = $"https://github.com/{repo}/pull/{prNumber}";
        await _client.PatchAsJsonAsync($"/api/runs/{run.Id}/pr-url", new { prUrl });
        _gitHubPr.SeedPrSummary(repo, prNumber,
            new PrSummary("Add endpoint", "agent/add-endpoint", Additions: 12, Deletions: 3, ChangedFiles: 2));

        var response = await _client.GetAsync($"/api/runs/{run.Id}/pr-summary");

        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        var summary = await response.Content.ReadFromJsonAsync<PrSummary>(TestJson.Options);
        Assert.NotNull(summary);
        Assert.Equal("Add endpoint", summary!.Title);
        Assert.Equal(12, summary.Additions);
        Assert.Equal(3, summary.Deletions);
        Assert.Equal(2, summary.ChangedFiles);
    }

    [Fact]
    public async Task GetPrSummary_Returns502_WhenGitHubFetchFails()
    {
        // A long delay keeps the run Running (and PrUrl null) for the test's duration.
        _executor.Enqueue(new RunBehavior(DelayMs: 3000));
        var task = await CreateTaskAsync();
        var run = await WaitForRunAsync(task.Id);

        var repo = task.Repo;
        const int prNumber = 7;
        var prUrl = $"https://github.com/{repo}/pull/{prNumber}";
        await _client.PatchAsJsonAsync($"/api/runs/{run.Id}/pr-url", new { prUrl });
        _gitHubPr.SeedPrSummaryFailure(repo, prNumber);

        var response = await _client.GetAsync($"/api/runs/{run.Id}/pr-summary");

        // A fetch failure must never resolve to the same 200 an unmeasured PR
        // would return — the caller needs to tell "couldn't measure" apart from
        // "nothing to measure yet".
        Assert.Equal(HttpStatusCode.BadGateway, response.StatusCode);
    }
}
