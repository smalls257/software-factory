using System.Net;
using System.Net.Http.Json;
using System.Text.Json;

namespace FactoryOrchestrator.Tests.Integration;

public class WorkerReadinessEndpointTests(PostgresFixture fx) : IClassFixture<PostgresFixture>
{
    [Fact]
    public async Task Put_Returns204_AndGetListsTheWorkerInCamelCase()
    {
        await using var app = fx.StartApi();
        var client = PostgresFixture.CreateAuthenticatedClient(app);

        var put = await client.PutAsJsonAsync("/api/worker/readiness", new
        {
            worker_id = "endpoint-w1", secret_names = new[] { "github_token", "model_api_key" },
            github = new { mode = "app", identities = new[] { "primary" }, codespaces = true }, sources = new[] { "file", "env" },
        });
        var get = await client.GetAsync("/api/workers/readiness");

        Assert.Equal(HttpStatusCode.NoContent, put.StatusCode);
        var row = (await get.Content.ReadFromJsonAsync<JsonElement>()).EnumerateArray()
            .Single(e => e.GetProperty("workerId").GetString() == "endpoint-w1");
        Assert.Equal("app", row.GetProperty("githubMode").GetString());
        Assert.False(row.GetProperty("stale").GetBoolean());
        Assert.Equal(2, row.GetProperty("secretNames").GetArrayLength());
    }

    [Fact]
    public async Task Put_WithAnInvalidName_Returns400InvalidRequest_WithoutEchoingTheValue()
    {
        await using var app = fx.StartApi();
        var client = PostgresFixture.CreateAuthenticatedClient(app);
        var token = "ghp_" + new string('b', 36);

        var put = await client.PutAsJsonAsync("/api/worker/readiness", new { worker_id = "w", secret_names = new[] { "ok_name", token } });

        Assert.Equal(HttpStatusCode.BadRequest, put.StatusCode);
        var body = await put.Content.ReadAsStringAsync();
        Assert.Contains("\"invalid_request\"", body);
        Assert.Contains("secret name #2 is not a valid name", body);
        Assert.DoesNotContain(token, body);
    }

    [Fact]
    public async Task BothRoutes_Return401_WithoutAnApiKey()
    {
        await using var app = fx.StartApi();
        var anonymous = app.CreateClient();

        Assert.Equal(HttpStatusCode.Unauthorized, (await anonymous.PutAsJsonAsync("/api/worker/readiness", new { worker_id = "w" })).StatusCode);
        Assert.Equal(HttpStatusCode.Unauthorized, (await anonymous.GetAsync("/api/workers/readiness")).StatusCode);
    }
}
