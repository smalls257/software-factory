using FactoryOrchestrator.Infrastructure.GitHub;
using FactoryOrchestrator.Core.Execution;
using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using CSharpFunctionalExtensions;
using Dapper;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Tests.Integration.Fakes;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;

namespace FactoryOrchestrator.Tests.Integration;

public class ReleaseKeptSandboxEndpointTests(PostgresFixture fx) : IClassFixture<PostgresFixture>
{
    private const string Name = "octo-factory-abc123";

    [Fact]
    public async Task Release_Returns200Released_AndTheRunNoLongerShowsTheSandbox()
    {
        var host = new StubHost(Result.Success<SandboxRelease, string>(SandboxRelease.Deleted));
        await using var app = StartWith(host);
        var client = PostgresFixture.CreateAuthenticatedClient(app);
        var runId = await SeedFailedRunAsync(kept: true);

        var response = await client.PostAsync($"/api/runs/{runId}/release-kept-sandbox", null);

        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        var body = await response.Content.ReadFromJsonAsync<JsonElement>();
        Assert.Equal("released", body.GetProperty("outcome").GetString());
        Assert.Equal([Name], host.Released);
        var run = await client.GetFromJsonAsync<JsonElement>($"/api/runs/{runId}");
        Assert.Equal(JsonValueKind.Null, run.GetProperty("keptSandboxName").ValueKind);
        Assert.Equal(JsonValueKind.Null, run.GetProperty("keptSandboxExpiresAt").ValueKind);
    }

    [Fact]
    public async Task Release_Returns409_WhenNothingIsKept()
    {
        var host = new StubHost(Result.Success<SandboxRelease, string>(SandboxRelease.Deleted));
        await using var app = StartWith(host);
        var client = PostgresFixture.CreateAuthenticatedClient(app);
        var runId = await SeedFailedRunAsync(kept: false);

        var response = await client.PostAsync($"/api/runs/{runId}/release-kept-sandbox", null);

        Assert.Equal(HttpStatusCode.Conflict, response.StatusCode);
        Assert.Empty(host.Released);
    }

    [Fact]
    public async Task Release_Returns502_AndLeavesTheSandboxOnTheRun_WhenTheHostRefuses()
    {
        var host = new StubHost(Result.Failure<SandboxRelease, string>("GitHub refused: HTTP 403"));
        await using var app = StartWith(host);
        var client = PostgresFixture.CreateAuthenticatedClient(app);
        var runId = await SeedFailedRunAsync(kept: true);

        var response = await client.PostAsync($"/api/runs/{runId}/release-kept-sandbox", null);

        Assert.Equal(HttpStatusCode.BadGateway, response.StatusCode);
        var run = await client.GetFromJsonAsync<JsonElement>($"/api/runs/{runId}");
        Assert.Equal(Name, run.GetProperty("keptSandboxName").GetString());
        Assert.NotEqual(JsonValueKind.Null, run.GetProperty("keptSandboxExpiresAt").ValueKind);
    }

    [Fact]
    public async Task Release_Returns502_AndKeepsTheRecord_WhenGitHubCannotSeeTheCodespaceBeforeItExpires()
    {
        var host = new StubHost(Result.Success<SandboxRelease, string>(SandboxRelease.NotVisible));
        await using var app = StartWith(host);
        var client = PostgresFixture.CreateAuthenticatedClient(app);
        var runId = await SeedFailedRunAsync(kept: true);

        var response = await client.PostAsync($"/api/runs/{runId}/release-kept-sandbox", null);

        Assert.Equal(HttpStatusCode.BadGateway, response.StatusCode);
        var body = await response.Content.ReadFromJsonAsync<JsonElement>();
        Assert.Contains("different account", body.GetProperty("detail").GetString());
        var run = await client.GetFromJsonAsync<JsonElement>($"/api/runs/{runId}");
        Assert.Equal(Name, run.GetProperty("keptSandboxName").GetString());
    }

    // A singleton host would capture the typed HttpClient's handler for the life of the process,
    // bypassing IHttpClientFactory's handler rotation (and its DNS refresh).
    [Fact]
    public async Task TheCodespaceHost_IsResolvedPerUse_SoTheHttpClientFactoryCanRotateItsHandler()
    {
        await using var app = fx.StartApi(_ => { });

        var first = ResolveHostInNewScope(app);
        var second = ResolveHostInNewScope(app);

        Assert.IsType<GitHubCodespaceHost>(first);
        Assert.NotSame(first, second);
    }

    private static IKeptSandboxHost ResolveHostInNewScope(WebApplicationFactory<Program> app)
    {
        using var scope = app.Services.CreateScope();
        return scope.ServiceProvider.GetRequiredService<IKeptSandboxHost>();
    }

    private WebApplicationFactory<Program> StartWith(StubHost host) =>
        fx.StartApi(services =>
        {
            services.RemoveAll<IKeptSandboxHost>();
            services.AddSingleton<IKeptSandboxHost>(host);
        });

    private async Task<Guid> SeedFailedRunAsync(bool kept)
    {
        var taskId = Guid.NewGuid();
        await using var conn = await fx.DataSource.OpenConnectionAsync();
        await conn.ExecuteAsync(
            "INSERT INTO tasks (id, title, description, repo, loop_ref, status, created_at, updated_at) " +
            "VALUES (@taskId, 't', 't', 'o/x', 'l@1', 'Failed', now(), now())", new { taskId });
        var runId = await TestRunSeed.InsertRunAsync(
            fx.DataSource, taskId, completedAt: DateTime.UtcNow, error: "boom");
        if (kept)
            await conn.ExecuteAsync(
                "UPDATE runs SET kept_sandbox_name = @Name, kept_sandbox_expires_at = now() + interval '5 hours' WHERE id = @runId",
                new { Name, runId });
        return runId;
    }

    private sealed class StubHost(Result<SandboxRelease, string> answer) : IKeptSandboxHost
    {
        public List<string> Released { get; } = [];

        public Task<Result<SandboxRelease, string>> ReleaseAsync(Guid runId, KeptSandbox kept, CancellationToken ct = default)
        {
            Released.Add(kept.Name);
            return Task.FromResult(answer);
        }
    }
}
