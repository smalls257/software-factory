using System.Net;
using System.Text.Json;
using Dapper;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.Extensions.DependencyInjection;

namespace FactoryOrchestrator.Tests.Integration;

// A task failed before it could start has no run to explain it; tasks.failure_reason is the only
// place the cause lives, so every task response must carry it or the user sees a bare "Failed".
public class TaskFailureReasonApiTests(PostgresFixture fx) : IClassFixture<PostgresFixture>
{
    private const string Reason = "agent 'coder' declares no model";

    [Fact]
    public async Task UnstartedFailure_ReasonRoundTripsFromDbToTaskListAndDetail()
    {
        await using var app = fx.StartApi();
        await fx.SeedProjectAsync("reason-app");
        var taskId = await SeedFailedUnstartedTaskAsync(app, "reason-app");
        var client = PostgresFixture.CreateAuthenticatedClient(app);

        var detail = await GetJsonAsync(client, $"/api/tasks/{taskId}");
        Assert.Equal(Reason, detail.GetProperty("failureReason").GetString());

        var list = await GetJsonAsync(client, "/api/tasks");
        var listed = list.EnumerateArray().Single(t => t.GetProperty("id").GetGuid() == taskId);
        Assert.Equal(Reason, listed.GetProperty("failureReason").GetString());
    }


    // The invariant: a reason is on the row only while the task's latest attempt failed before a run
    // started. Each way a new attempt begins must clear it, or a stale cause outlives the fix.
    [Fact]
    public async Task FailUnstarted_SetsTheReason()
    {
        await using var app = fx.StartApi();
        await fx.SeedProjectAsync("reason-app");
        var taskId = await SeedFailedUnstartedTaskAsync(app, "reason-app");
        Assert.Equal(Reason, await ReasonOfAsync(app, taskId));
    }

    [Theory]
    [InlineData(null)]
    [InlineData(RerunStart.Main)]
    [InlineData(RerunStart.SavedWork)]
    public async Task Requeue_ClearsTheReason(RerunStart? startFrom)
    {
        await using var app = fx.StartApi();
        await fx.SeedProjectAsync("reason-app");
        var taskId = await SeedFailedUnstartedTaskAsync(app, "reason-app");

        Assert.Equal(1, await QueueOf(app).RequeueAsync(taskId, startFrom));

        Assert.Null(await ReasonOfAsync(app, taskId));
    }

    [Fact]
    public async Task SchedulerClaim_ClearsTheReason()
    {
        await using var app = fx.StartApi();
        await fx.SeedProjectAsync("reason-app");
        var taskId = await SeedFailedUnstartedTaskAsync(app, "reason-app");
        await SetStatusKeepingReasonAsync(taskId, "Queued");

        Assert.Equal(RunSlotClaim.Claimed, await QueueOf(app).TryClaimRunSlotAsync(taskId, Guid.NewGuid()));

        Assert.Null(await ReasonOfAsync(app, taskId));
    }

    [Fact]
    public async Task SubmittedRunBegin_ClearsTheReason()
    {
        await using var app = fx.StartApi();
        await fx.SeedProjectAsync("reason-app");
        var taskId = await SeedFailedUnstartedTaskAsync(app, "reason-app");

        Assert.True(await QueueOf(app).BeginSubmittedRunAsync(taskId, FactoryTaskStatus.Failed, Guid.NewGuid()));

        Assert.Null(await ReasonOfAsync(app, taskId));
    }

    [Fact]
    public async Task RewindTakeover_ClearsTheReason()
    {
        await using var app = fx.StartApi();
        await fx.SeedProjectAsync("reason-app");
        var taskId = await SeedFailedUnstartedTaskAsync(app, "reason-app");

        var reentry = await QueueOf(app).TakeOverEndedTaskForRewindAsync(taskId, FactoryTaskStatus.Failed, Guid.NewGuid());

        Assert.True(reentry.Taken);
        Assert.Null(await ReasonOfAsync(app, taskId));
    }

    private static ITaskQueue QueueOf(Microsoft.AspNetCore.Mvc.Testing.WebApplicationFactory<Program> app)
        => app.Services.CreateScope().ServiceProvider.GetRequiredService<ITaskQueue>();

    private static async Task<string?> ReasonOfAsync(
        Microsoft.AspNetCore.Mvc.Testing.WebApplicationFactory<Program> app, Guid taskId)
    {
        var detail = await GetJsonAsync(PostgresFixture.CreateAuthenticatedClient(app), $"/api/tasks/{taskId}");
        return detail.TryGetProperty("failureReason", out var reason) ? reason.GetString() : null;
    }

    // Moves only the status, so the claim under test is the one thing that can clear the reason.
    private async Task SetStatusKeepingReasonAsync(Guid taskId, string status)
    {
        await using var conn = await fx.DataSource.OpenConnectionAsync();
        await conn.ExecuteAsync("UPDATE tasks SET status = @status, claim_id = NULL WHERE id = @taskId", new { status, taskId });
    }

    private static async Task<JsonElement> GetJsonAsync(HttpClient client, string path)
    {
        var resp = await client.GetAsync(path);
        Assert.Equal(HttpStatusCode.OK, resp.StatusCode);
        return JsonDocument.Parse(await resp.Content.ReadAsStringAsync()).RootElement.Clone();
    }

    private static async Task<Guid> SeedFailedUnstartedTaskAsync(
        Microsoft.AspNetCore.Mvc.Testing.WebApplicationFactory<Program> app, string project)
    {
        using var scope = app.Services.CreateScope();
        var services = scope.ServiceProvider;
        var projectId = (await services.GetRequiredService<IProjectRepository>().GetByNameAsync(project)).Value.Id;
        var task = new FactoryTask
        {
            Id = Guid.NewGuid(), Title = "unpinnable", Description = "unpinnable", Repo = "me/app", ProjectId = projectId,
            LoopRef = "sf-acceptance@4", Status = FactoryTaskStatus.Running, CreatedAt = DateTime.UtcNow, UpdatedAt = DateTime.UtcNow,
        };
        await services.GetRequiredService<ITaskRepository>().CreateAsync(task);
        Assert.True(await services.GetRequiredService<ITaskQueue>().FailUnstartedAsync(task.Id, Reason));
        return task.Id;
    }
}
