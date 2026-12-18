using System.Net;
using System.Net.Http.Json;
using FactoryOrchestrator.Api.Controllers;
using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Tests.Integration.Fakes;
using Microsoft.Extensions.DependencyInjection;

namespace FactoryOrchestrator.Tests.Integration;

[Collection("Integration")]
public class OrchestratorE2ETests(OrchestratorFixture fixture)
    : IClassFixture<OrchestratorFixture>, IAsyncLifetime
{
    private readonly HttpClient _client = fixture.CreateAuthenticatedClient();
    private readonly FakeTaskRunStarter _executor =
        fixture.Factory.Services.GetRequiredService<FakeTaskRunStarter>();

    // Clear any unconsumed behaviors left by a previous test before each test runs.
    public Task InitializeAsync() { _executor.ClearBehaviors(); return Task.CompletedTask; }
    public Task DisposeAsync() => Task.CompletedTask;

    // ── Helpers ───────────────────────────────────────────────────────────────

    // Unique repo per test prevents repo-level claim collisions between parallel tests
    private static string UniqueRepo() => $"test/repo-{Guid.NewGuid():N}";

    private CreateTaskRequest TaskRequest(string? repo = null) => new(
        Description: "Add hello world endpoint",
        Repo: repo ?? UniqueRepo(),
        LoopRef: "sf-acceptance@4");

    private async Task<FactoryTask> CreateTaskAsync(CreateTaskRequest req)
    {
        var response = await _client.PostAsJsonAsync("/api/tasks", req);
        response.EnsureSuccessStatusCode();
        return (await response.Content.ReadFromJsonAsync<FactoryTask>(TestJson.Options))!;
    }

    /// <summary>Poll GET /api/tasks/{id} until predicate is true or timeout.</summary>
    private async Task<FactoryTask> PollTaskAsync(
        Guid id,
        Func<FactoryTask, bool> until,
        int maxAttempts = 40,
        int delayMs = 250)
    {
        for (var i = 0; i < maxAttempts; i++)
        {
            await Task.Delay(delayMs);
            var response = await _client.GetAsync($"/api/tasks/{id}");
            var task = (await response.Content.ReadFromJsonAsync<FactoryTask>(TestJson.Options))!;
            if (until(task)) return task;
        }
        // Final read — let the assertion fail with the actual state
        var final = await _client.GetAsync($"/api/tasks/{id}");
        return (await final.Content.ReadFromJsonAsync<FactoryTask>(TestJson.Options))!;
    }

    // ── Tests ─────────────────────────────────────────────────────────────────

    /// <summary>
    /// Full happy path: task is created, scheduler picks it up, the fake executor
    /// publishes run.completed, EventProcessorService finalises state.
    /// </summary>
    [Fact]
    public async Task FullLifecycle_TaskCompletesWithRunAndPrUrl()
    {
        _executor.Enqueue(new RunBehavior(PrUrl: "https://github.com/test/repo/pull/42"));

        // 1. Create the task
        var task = await CreateTaskAsync(TaskRequest());
        Assert.Equal(FactoryTaskStatus.Queued, task.Status);

        // 2. Wait for the scheduler → executor → event processor chain to finish
        var completed = await PollTaskAsync(task.Id, t => t.Status == FactoryTaskStatus.Completed);
        Assert.Equal(FactoryTaskStatus.Completed, completed.Status);

        // 3. Verify a run was created and has the PR URL
        var runsResponse = await _client.GetAsync($"/api/runs?taskId={task.Id}");
        runsResponse.EnsureSuccessStatusCode();
        var runs = (await runsResponse.Content.ReadFromJsonAsync<PagedRuns>(TestJson.Options))!;

        Assert.Single(runs.Items);
        Assert.Equal(RunStatus.Completed, runs.Items[0].Status);
        Assert.Equal("https://github.com/test/repo/pull/42", runs.Items[0].PrUrl);
        Assert.NotNull(runs.Items[0].CompletedAt);
    }

    /// <summary>
    /// Failure path: the fake executor publishes run.failed; EventProcessorService
    /// sets the task to Failed with the error message.
    /// </summary>
    [Fact]
    public async Task FullLifecycle_TaskFailsWhenRunFails()
    {
        _executor.Enqueue(new RunBehavior(ShouldFail: true, Error: "build failed: tests red"));

        var task = await CreateTaskAsync(TaskRequest());

        var failed = await PollTaskAsync(task.Id, t =>
            t.Status is FactoryTaskStatus.Failed or FactoryTaskStatus.Completed);

        Assert.Equal(FactoryTaskStatus.Failed, failed.Status);

        // Verify the run captures the error
        var runsResponse = await _client.GetAsync($"/api/runs?taskId={task.Id}");
        var runs = (await runsResponse.Content.ReadFromJsonAsync<PagedRuns>(TestJson.Options))!;
        Assert.Single(runs.Items);
        Assert.Equal(RunStatus.Failed, runs.Items[0].Status);
        Assert.Equal("build failed: tests red", runs.Items[0].Error);
    }

    /// <summary>
    /// Cancellation: a queued task can be cancelled before the scheduler picks it up.
    /// The scheduler polls every 1s in tests — cancelling immediately keeps it Queued.
    /// </summary>
    [Fact]
    public async Task CancelTask_WhenQueued_ReturnsCancelledStatus()
    {
        // Pause executor delivery so the task stays Queued long enough to cancel.
        // A 2s delay gives the test time to cancel before scheduler fires.
        _executor.Enqueue(new RunBehavior(DelayMs: 2000));

        var task = await CreateTaskAsync(TaskRequest());
        Assert.Equal(FactoryTaskStatus.Queued, task.Status);

        // Cancel immediately while Queued. Endpoint returns 200 with a CancelTaskResult
        // body describing the cascade (lifecycle parent + blueprint runs).
        var cancelResponse = await _client.DeleteAsync($"/api/tasks/{task.Id}");
        Assert.Equal(HttpStatusCode.OK, cancelResponse.StatusCode);

        // Verify the task is Cancelled (may briefly be Queued, poll briefly)
        var cancelled = await PollTaskAsync(task.Id, t => t.Status == FactoryTaskStatus.Cancelled);
        Assert.Equal(FactoryTaskStatus.Cancelled, cancelled.Status);
    }

    /// <summary>
    /// API shape: GET /api/runs?taskId filters correctly and returns the right run.
    /// </summary>
    [Fact]
    public async Task GetRuns_FiltersByTaskId()
    {
        _executor.Enqueue(new RunBehavior());
        _executor.Enqueue(new RunBehavior());

        var task1 = await CreateTaskAsync(TaskRequest());
        var task2 = await CreateTaskAsync(TaskRequest());

        // Wait for both to complete
        await PollTaskAsync(task1.Id, t => t.Status == FactoryTaskStatus.Completed);
        await PollTaskAsync(task2.Id, t => t.Status == FactoryTaskStatus.Completed);

        var response = await _client.GetAsync($"/api/runs?taskId={task1.Id}");
        var runs = (await response.Content.ReadFromJsonAsync<PagedRuns>(TestJson.Options))!;

        // Only runs for task1, not task2
        Assert.All(runs.Items, r => Assert.Equal(task1.Id, r.TaskId));
        Assert.DoesNotContain(runs.Items, r => r.TaskId == task2.Id);
    }
}
