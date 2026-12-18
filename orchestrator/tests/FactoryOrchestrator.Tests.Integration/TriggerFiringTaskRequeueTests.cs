using System.Net;
using System.Net.Http.Json;
using Dapper;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Tests.Integration.Fakes;
using Microsoft.Extensions.DependencyInjection;
using Npgsql;

namespace FactoryOrchestrator.Tests.Integration;

// P3: a Trigger firing's task is run only by its firing -- one run, recorded on the firing, watched by
// the Trigger's workflow. Requeued by hand it would be run again by the scheduler on the
// blueprint path, behind the firing's back. Every requeue path refuses it and tells the operator
// to re-fire the Trigger instead; the marker is a column, not "a firing row has this id", since a
// deleted Trigger's firings cascade away while their tasks remain.
public class TriggerFiringTaskRequeueTests(PostgresFixture fx) : IClassFixture<PostgresFixture>
{
    [Fact]
    public async Task Requeue_OfAFiringsTask_Is409TellingTheOperatorToReFire()
    {
        await using var app = fx.StartApi();
        var taskId = await SeedTaskAsync(app, firingOwned: true);

        var resp = await PostgresFixture.CreateAuthenticatedClient(app).PostAsync($"/api/tasks/{taskId}/requeue", null);

        Assert.Equal(HttpStatusCode.Conflict, resp.StatusCode);
        Assert.Contains("re-fire the Trigger", await resp.Content.ReadAsStringAsync());
        Assert.Equal((FactoryTaskStatus.Failed, "sf-acceptance@4"), await ReadAsync(taskId));
    }

    // The refusal is the firing marker, not the status: an ordinary Failed task still requeues.
    [Fact]
    public async Task Requeue_OfAnOrdinaryFailedTask_StillRequeues()
    {
        await using var app = fx.StartApi();
        var taskId = await SeedTaskAsync(app, firingOwned: false);

        var resp = await PostgresFixture.CreateAuthenticatedClient(app).PostAsync($"/api/tasks/{taskId}/requeue", null);

        Assert.Equal(HttpStatusCode.NoContent, resp.StatusCode);
        Assert.Equal(FactoryTaskStatus.Queued, (await ReadAsync(taskId)).Status);
    }

    // The queue itself never requeues a firing's task, whichever caller asks (defence in depth
    // under the named refusal above).
    [Fact]
    public async Task TheQueue_NeverRequeuesAFiringsTask()
    {
        await using var app = fx.StartApi();
        var taskId = await SeedTaskAsync(app, firingOwned: true);
        using var scope = app.Services.CreateScope();
        var queue = scope.ServiceProvider.GetRequiredService<ITaskQueue>();

        Assert.Equal(0, await queue.RequeueAsync(taskId));
        Assert.Equal((FactoryTaskStatus.Failed, "sf-acceptance@4"), await ReadAsync(taskId));
    }

    // Every manual re-run path refuses a firing's task, whatever its status: a firing's task runs
    // only through its Trigger. POST /api/runs naming it (here Completed, so not P1's Running refusal).
    [Fact]
    public async Task SubmitRun_NamingAFiringsTask_Is409TellingTheOperatorToReFire()
    {
        await using var app = fx.StartApi();
        await fx.SeedProjectAsync("firing-app");
        var taskId = await SeedTaskAsync(app, firingOwned: true, FactoryTaskStatus.Completed, project: "firing-app");

        var resp = await PostgresFixture.CreateAuthenticatedClient(app).PostAsJsonAsync("/api/runs", new
        {
            project = "firing-app", task_id = taskId.ToString(), repo = "me/app", loop = "sf-acceptance@4",
        });

        await AssertReFireConflictAsync(resp);
        Assert.Equal((FactoryTaskStatus.Completed, "sf-acceptance@4"), await ReadAsync(taskId));
    }

    [Fact]
    public async Task Rewind_OfAFiringsRun_Is409AndStartsNoRun()
    {
        await using var app = fx.StartApi();
        var taskId = await SeedTaskAsync(app, firingOwned: true, FactoryTaskStatus.Failed);
        var runId = await SeedRunAsync(app, taskId);

        var resp = await PostgresFixture.CreateAuthenticatedClient(app)
            .PostAsJsonAsync($"/api/runs/{runId}/rewind", new { stepId = Guid.NewGuid(), startNode = "coder" });

        await AssertReFireConflictAsync(resp);
        Assert.Equal(1, await CountRunsAsync(taskId));
    }

    [Fact]
    public async Task RetryFromEscalation_OfAFiringsTask_Is409AndStartsNoRun()
    {
        await using var app = fx.StartApi();
        var taskId = await SeedTaskAsync(app, firingOwned: true, FactoryTaskStatus.Failed);
        await SeedRunAsync(app, taskId);

        var resp = await PostgresFixture.CreateAuthenticatedClient(app).PostAsync($"/api/tasks/{taskId}/retry-from-escalation", null);

        await AssertReFireConflictAsync(resp);
        Assert.Equal(1, await CountRunsAsync(taskId));
    }

    private static async Task AssertReFireConflictAsync(HttpResponseMessage resp)
    {
        Assert.Equal(HttpStatusCode.Conflict, resp.StatusCode);
        Assert.Contains("re-fire the Trigger instead", await resp.Content.ReadAsStringAsync());
    }

    private static async Task<Guid> SeedRunAsync(Microsoft.AspNetCore.Mvc.Testing.WebApplicationFactory<Program> app, Guid taskId)
    {
        using var scope = app.Services.CreateScope();
        return await TestRunSeed.InsertRunAsync(
            scope.ServiceProvider.GetRequiredService<NpgsqlDataSource>(),
            taskId,
            completedAt: DateTime.UtcNow,
            error: "failed");
    }

    private async Task<int> CountRunsAsync(Guid taskId)
    {
        await using var conn = new NpgsqlConnection(fx.ConnectionString);
        return await conn.ExecuteScalarAsync<int>("SELECT COUNT(*) FROM runs WHERE task_id = @taskId", new { taskId });
    }

    private static async Task<Guid> SeedTaskAsync(Microsoft.AspNetCore.Mvc.Testing.WebApplicationFactory<Program> app, bool firingOwned,
        FactoryTaskStatus status = FactoryTaskStatus.Failed, string? project = null)
    {
        using var scope = app.Services.CreateScope();
        var projectId = project is null ? null
            : (Guid?)(await scope.ServiceProvider.GetRequiredService<IProjectRepository>().GetByNameAsync(project)).Value.Id;
        var created = await scope.ServiceProvider.GetRequiredService<ITaskRepository>().CreateAsync(new FactoryTask
        {
            Title = "fired", Description = "fired", Repo = "me/app", LoopRef = "sf-acceptance@4", ProjectId = projectId,
            Status = status, TriggerFiringId = firingOwned ? Guid.NewGuid() : null,
        });
        return created.Id;
    }

    private async Task<(FactoryTaskStatus Status, string LoopRef)> ReadAsync(Guid taskId)
    {
        await using var conn = new NpgsqlConnection(fx.ConnectionString);
        var row = await conn.QuerySingleAsync<(string Status, string LoopRef)>(
            "SELECT status, loop_ref FROM tasks WHERE id = @taskId", new { taskId });
        return (Enum.Parse<FactoryTaskStatus>(row.Status), row.LoopRef);
    }
}
