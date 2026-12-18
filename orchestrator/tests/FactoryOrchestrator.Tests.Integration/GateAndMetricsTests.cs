using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Tests.Integration.Fakes;
using Microsoft.Extensions.DependencyInjection;

namespace FactoryOrchestrator.Tests.Integration;

[Collection("Integration")]
public class GateAndMetricsTests(OrchestratorFixture fixture)
    : IClassFixture<OrchestratorFixture>, IAsyncLifetime
{
    private readonly HttpClient _client = fixture.CreateAuthenticatedClient();
    private readonly FakeTaskRunStarter _executor =
        fixture.Factory.Services.GetRequiredService<FakeTaskRunStarter>();
    private readonly ICycleLeaseRepository _leases =
        fixture.Factory.Services.GetRequiredService<ICycleLeaseRepository>();
    private readonly IRunControl _runControl =
        fixture.Factory.Services.GetRequiredService<IRunControl>();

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

    // ── Gate endpoint tests ───────────────────────────────────────────────────

    [Fact]
    public async Task ApproveGate_Returns404_WhenRunDoesNotExist()
    {
        var response = await _client.PostAsJsonAsync(
            $"/api/runs/{Guid.NewGuid()}/approve-gate", new { });

        Assert.Equal(HttpStatusCode.NotFound, response.StatusCode);
    }

    [Fact]
    public async Task RejectGate_Returns404_WhenRunDoesNotExist()
    {
        var response = await _client.PostAsJsonAsync(
            $"/api/runs/{Guid.NewGuid()}/reject-gate", new { });

        Assert.Equal(HttpStatusCode.NotFound, response.StatusCode);
    }

    private async Task<Guid> CreateWaitingGateRunAsync()
    {
        var task = new FactoryTask
        {
            Id = Guid.NewGuid(), Title = "gate task", Description = "waiting gate", Repo = UniqueRepo(),
            LoopRef = "sf-acceptance@4", Status = FactoryTaskStatus.Running, ClaimId = Guid.NewGuid(),
        };
        await fixture.GetService<ITaskRepository>().CreateAsync(task);
        var runId = Guid.NewGuid();
        await _runControl.StartQueuedRunAsync(new NewQueuedRun(runId, task.Id, task.ClaimId, Guid.NewGuid(), "sha256:gate"));
        var claim = await _leases.ClaimNextAsync("gate-test-worker");
        Assert.True(claim.HasValue);
        var lease = new CycleLeaseKey(claim.Value.RunId, claim.Value.CycleNumber, claim.Value.LeaseToken);
        var suspended = await _leases.SuspendAtGateAsync(
            new SuspendGateRequest(lease, "human_gate", "{}", null, "Awaiting approval"), default);
        Assert.True(suspended.IsSuccess);
        return claim.Value.RunId;
    }

    [Fact]
    public async Task ApproveGate_Returns204_ForWaitingGateRun()
    {
        var runId = await CreateWaitingGateRunAsync();

        var response = await _client.PostAsJsonAsync(
            $"/api/runs/{runId}/approve-gate",
            new { comment = "Looks good" });

        Assert.Equal(HttpStatusCode.NoContent, response.StatusCode);
    }

    [Fact]
    public async Task RejectGate_Returns204_ForWaitingGateRun()
    {
        var runId = await CreateWaitingGateRunAsync();

        var response = await _client.PostAsJsonAsync(
            $"/api/runs/{runId}/reject-gate",
            new { comment = "Needs changes before proceeding" });

        Assert.Equal(HttpStatusCode.NoContent, response.StatusCode);
    }

    [Fact]
    public async Task ApproveGate_Returns409_WhenRunIsAlreadyCompleted()
    {
        _executor.Enqueue(new RunBehavior(PrUrl: "https://github.com/test/pr/3"));

        var task = await CreateTaskAsync();

        // Poll until the run completes
        Run? completedRun = null;
        for (var i = 0; i < 40; i++)
        {
            await Task.Delay(250);
            var runsResp = await _client.GetAsync($"/api/runs?taskId={task.Id}");
            var runs = (await runsResp.Content.ReadFromJsonAsync<PagedRuns>(TestJson.Options))!;
            if (runs.Items.Count > 0 && runs.Items[0].Status == RunStatus.Completed)
            {
                completedRun = runs.Items[0];
                break;
            }
        }

        Assert.NotNull(completedRun);

        var response = await _client.PostAsJsonAsync(
            $"/api/runs/{completedRun.Id}/approve-gate", new { });

        Assert.Equal(HttpStatusCode.Conflict, response.StatusCode);
    }

    // ── Metrics endpoint tests ────────────────────────────────────────────────

    [Fact]
    public async Task GetMetrics_Returns200_WithExpectedShape()
    {
        var response = await _client.GetAsync("/api/analytics/metrics");

        Assert.Equal(HttpStatusCode.OK, response.StatusCode);

        var body = await response.Content.ReadFromJsonAsync<JsonElement>();

        // Verify all expected fields are present
        Assert.True(body.TryGetProperty("totalRunsToday", out _), "Missing totalRunsToday");
        Assert.True(body.TryGetProperty("totalRunsLast7Days", out _), "Missing totalRunsLast7Days");
        Assert.True(body.TryGetProperty("successRateLast7Days", out _), "Missing successRateLast7Days");
        Assert.True(body.TryGetProperty("avgDurationSecondsLast7Days", out _), "Missing avgDurationSecondsLast7Days");
        Assert.True(body.TryGetProperty("retryCountLast7Days", out _), "Missing retryCountLast7Days");
        Assert.True(body.TryGetProperty("queueDepth", out _), "Missing queueDepth");
        Assert.True(body.TryGetProperty("activeRuns", out _), "Missing activeRuns");
        Assert.True(body.TryGetProperty("dailyBreakdown", out _), "Missing dailyBreakdown");
    }

    [Fact]
    public async Task GetMetrics_ReflectsCompletedRun()
    {
        _executor.Enqueue(new RunBehavior(PrUrl: "https://github.com/test/pr/10"));

        var task = await CreateTaskAsync();

        // Wait for task to complete
        for (var i = 0; i < 40; i++)
        {
            await Task.Delay(250);
            var t = await _client.GetAsync($"/api/tasks/{task.Id}");
            var taskState = (await t.Content.ReadFromJsonAsync<FactoryTask>(TestJson.Options))!;
            if (taskState.Status == FactoryTaskStatus.Completed) break;
        }

        var response = await _client.GetAsync("/api/analytics/metrics");
        var body = await response.Content.ReadFromJsonAsync<JsonElement>();

        // At least one run should be present
        var total = body.GetProperty("totalRunsLast7Days").GetInt32();
        Assert.True(total >= 1, $"Expected at least 1 run, got {total}");

        // Success rate should be positive
        var successRate = body.GetProperty("successRateLast7Days").GetDouble();
        Assert.True(successRate > 0, $"Expected positive success rate, got {successRate}");
    }
}
