using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using Dapper;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.Extensions.DependencyInjection;
using Npgsql;

namespace FactoryOrchestrator.Tests.Integration;

public class SubmitRunEndpointTests(PostgresFixture fx) : IClassFixture<PostgresFixture>
{
    private record RunResponse(Guid run_id, Guid task_id, string dashboard_url);

    [Fact]
    public async Task Post_Returns202WithRunAndTaskIds_OnHappyPath()
    {
        await using var app = fx.StartApi();
        var client = PostgresFixture.CreateAuthenticatedClient(app);
        await fx.SeedProjectAsync("my-app");

        var body = new
        {
            project = "my-app",
            task_id = (string?)null,
            task = "fix auth bug",
            repo = "me/app",
            loop = "sf-acceptance@4",
            @namespace = "local",
            @params = new Dictionary<string, object?> { ["sha"] = "deadbeef" },
        };

        var resp = await client.PostAsJsonAsync("/api/runs", body);
        Assert.Equal(HttpStatusCode.Accepted, resp.StatusCode);

        var parsed = await resp.Content.ReadFromJsonAsync<RunResponse>(
            new JsonSerializerOptions { PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower });
        Assert.NotEqual(Guid.Empty, parsed!.run_id);
        Assert.NotEqual(Guid.Empty, parsed.task_id);
        Assert.Contains(parsed.run_id.ToString(), parsed.dashboard_url);

        await using var conn = new NpgsqlConnection(fx.ConnectionString);
        var cycleStatus = await conn.QuerySingleOrDefaultAsync<string>(
            "SELECT status FROM run_cycles WHERE run_id = @runId AND cycle_number = 0",
            new { runId = parsed.run_id });
        Assert.Equal("queued", cycleStatus);
    }

    [Fact]
    public async Task Post_Returns404_WhenProjectUnknown()
    {
        await using var app = fx.StartApi();
        var client = PostgresFixture.CreateAuthenticatedClient(app);

        var body = new
        {
            project = "does-not-exist",
            task = "t",
            repo = "r",
            loop = "sf-acceptance@4",
        };

        var resp = await client.PostAsJsonAsync("/api/runs", body);
        Assert.Equal(HttpStatusCode.NotFound, resp.StatusCode);
    }

    [Fact]
    public async Task Post_Returns422_WithTheReason_WhenLoopRefUnresolved()
    {
        await using var app = fx.StartApi();
        var client = PostgresFixture.CreateAuthenticatedClient(app);
        await fx.SeedProjectAsync("app");

        var body = new
        {
            project = "app",
            task = "t",
            repo = "r",
            loop = "unknown-loop@99",
        };

        var resp = await client.PostAsJsonAsync("/api/runs", body);
        Assert.Equal(HttpStatusCode.UnprocessableEntity, resp.StatusCode);
        Assert.Contains("unknown-loop@99", await resp.Content.ReadAsStringAsync());
    }

    [Fact]
    public async Task Post_Returns409_WhenTheTaskIsAlreadyRunning()
    {
        await using var app = fx.StartApi();
        var client = PostgresFixture.CreateAuthenticatedClient(app);
        await fx.SeedProjectAsync("running-app");
        var (taskId, claim) = await SeedRunningTaskAsync(app, "running-app");

        var resp = await client.PostAsJsonAsync("/api/runs", new
        {
            project = "running-app",
            task_id = taskId.ToString(),
            repo = "me/app",
            loop = "sf-acceptance@4",
        });

        Assert.Equal(HttpStatusCode.Conflict, resp.StatusCode);
        Assert.Contains("already Running", await resp.Content.ReadAsStringAsync());
        using var scope = app.Services.CreateScope();
        var stored = (await scope.ServiceProvider.GetRequiredService<ITaskRepository>().GetByIdAsync(taskId)).Value;
        Assert.Equal((FactoryTaskStatus.Running, (Guid?)claim), (stored.Status, stored.ClaimId));
    }

    private static async Task<(Guid TaskId, Guid Claim)> SeedRunningTaskAsync(
        Microsoft.AspNetCore.Mvc.Testing.WebApplicationFactory<Program> app, string project)
    {
        using var scope = app.Services.CreateScope();
        var services = scope.ServiceProvider;
        var projectId = (await services.GetRequiredService<IProjectRepository>().GetByNameAsync(project)).Value.Id;
        var task = new FactoryTask
        {
            Id = Guid.NewGuid(),
            Title = "live",
            Description = "live",
            Repo = "me/app",
            ProjectId = projectId,
            LoopRef = "sf-acceptance@4",
            Status = FactoryTaskStatus.Completed,
            CreatedAt = DateTime.UtcNow,
            UpdatedAt = DateTime.UtcNow,
        };
        await services.GetRequiredService<ITaskRepository>().CreateAsync(task);
        var claim = Guid.NewGuid();
        Assert.True(await services.GetRequiredService<ITaskQueue>().BeginSubmittedRunAsync(task.Id, FactoryTaskStatus.Completed, claim));
        return (task.Id, claim);
    }
}
