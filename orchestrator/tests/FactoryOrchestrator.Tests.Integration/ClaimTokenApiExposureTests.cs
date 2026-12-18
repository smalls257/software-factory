using System.Net;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Tests.Integration.Fakes;
using Microsoft.Extensions.DependencyInjection;
using Npgsql;

namespace FactoryOrchestrator.Tests.Integration;

// tasks.claim_id and runs.claim_id are internal ownership tokens: a client holding one could
// only misuse it, and nothing in the API needs it. Both models are hydrated with it on every
// read, so the API's serialization must leave it out.
public class ClaimTokenApiExposureTests(PostgresFixture fx) : IClassFixture<PostgresFixture>
{
    [Fact]
    public async Task TaskAndRunResponses_DoNotExposeTheClaimToken()
    {
        await using var app = fx.StartApi();
        await fx.SeedProjectAsync("ownership-app");
        var (taskId, runId, claim) = await SeedClaimedTaskWithRunAsync(app, "ownership-app");
        var client = PostgresFixture.CreateAuthenticatedClient(app);

        foreach (var path in new[] { "/api/tasks", $"/api/tasks/{taskId}", "/api/runs", $"/api/runs/{runId}" })
        {
            var resp = await client.GetAsync(path);
            Assert.Equal(HttpStatusCode.OK, resp.StatusCode);
            var body = await resp.Content.ReadAsStringAsync();
            var at = body.IndexOf("claim", StringComparison.OrdinalIgnoreCase);
            Assert.True(at < 0, $"{path}: {(at < 0 ? "" : body.Substring(Math.Max(0, at - 80), Math.Min(160, body.Length - Math.Max(0, at - 80))))}");
            Assert.DoesNotContain(claim.ToString(), body, StringComparison.OrdinalIgnoreCase);
        }
    }

    private static async Task<(Guid TaskId, Guid RunId, Guid Claim)> SeedClaimedTaskWithRunAsync(
        Microsoft.AspNetCore.Mvc.Testing.WebApplicationFactory<Program> app, string project)
    {
        using var scope = app.Services.CreateScope();
        var services = scope.ServiceProvider;
        var projectId = (await services.GetRequiredService<IProjectRepository>().GetByNameAsync(project)).Value.Id;
        var task = new FactoryTask
        {
            Id = Guid.NewGuid(), Title = "owned task", Description = "owned task", Repo = "me/app", ProjectId = projectId,
            LoopRef = "sf-acceptance@4", Status = FactoryTaskStatus.Completed, CreatedAt = DateTime.UtcNow, UpdatedAt = DateTime.UtcNow,
        };
        await services.GetRequiredService<ITaskRepository>().CreateAsync(task);
        var claim = Guid.NewGuid();
        Assert.True(await services.GetRequiredService<ITaskQueue>().BeginSubmittedRunAsync(task.Id, FactoryTaskStatus.Completed, claim));
        var runId = await TestRunSeed.InsertRunAsync(services.GetRequiredService<NpgsqlDataSource>(), task.Id, claimId: claim);
        return (task.Id, runId, claim);
    }
}
