using System.Net;
using FactoryOrchestrator.Tests.Integration.Fakes;
using Microsoft.AspNetCore.Routing;
using Microsoft.Extensions.DependencyInjection;
using Npgsql;

namespace FactoryOrchestrator.Tests.Integration;

// Violation prevented: Leaky Narrative. Masking only works if every read path remembers to do it, so
// this walks EVERY GET route and fails if a planted credential shows up in any body.
public class NoSecretValueInResponsesTests(PostgresFixture fx) : IClassFixture<PostgresFixture>
{
    private const string GithubEnvSentinel = "sentinel-github-env-4f9c1a";
    private const string JiraEnvSentinel = "sentinel-jira-env-7b2e8d";
    private const string FactoryTokenSentinel = "sentinel-factory-token-0c5a3e";
    private const string ProviderEnvSentinel = "sentinel-provider-env-91d6f2";

    // Streams never complete, so a body cannot be read; the values they carry come from the same
    // stores covered by the other routes.
    private static readonly Dictionary<string, string> SkippedRoutes = new()
    {
        ["hubs"] = "SignalR hubs are websockets, not request/response",
    };

    [Fact]
    public async Task NoGetEndpointReturnsAPlantedSecret()
    {
        using var env = new EnvScope(("GITHUB_TOKEN", GithubEnvSentinel), ("JIRA_API_TOKEN", JiraEnvSentinel));
        await using var app = fx.StartApi();
        var seeded = await SeedSentinelsAsync(app);
        var client = PostgresFixture.CreateAuthenticatedClient(app);
        client.Timeout = TimeSpan.FromSeconds(15);

        var paths = GetPaths(app, seeded).ToList();
        // Guards against a route walk that silently covers nothing.
        Assert.True(paths.Count > 20, $"only {paths.Count} GET routes found");
        var leaks = new List<string>();
        foreach (var path in paths)
            if (await LeakedSentinelAsync(client, path) is { } sentinel) leaks.Add($"{path} -> {sentinel}");

        Assert.True(leaks.Count == 0, string.Join("\n", leaks));
    }

    [Fact]
    public async Task RegistryTokenRoute_IsGone()
    {
        await using var app = fx.StartApi();
        var client = PostgresFixture.CreateAuthenticatedClient(app);

        var response = await client.PostAsync("/api/github/registry-token", null);

        Assert.Equal(HttpStatusCode.NotFound, response.StatusCode);
    }

    private static async Task<string?> LeakedSentinelAsync(HttpClient client, string path)
    {
        try
        {
            var body = await (await client.GetAsync(path)).Content.ReadAsStringAsync();
            return new[] { GithubEnvSentinel, JiraEnvSentinel, FactoryTokenSentinel, ProviderEnvSentinel }
                .FirstOrDefault(s => body.Contains(s, StringComparison.Ordinal));
        }
        catch (TaskCanceledException)
        {
            throw new Xunit.Sdk.XunitException($"{path} did not answer in 15s; add it to SkippedRoutes with a reason if it is a stream");
        }
    }

    private static IEnumerable<string> GetPaths(Microsoft.AspNetCore.Mvc.Testing.WebApplicationFactory<Program> app, Seeded seeded) =>
        app.Services.GetServices<EndpointDataSource>().SelectMany(s => s.Endpoints).OfType<RouteEndpoint>()
            .Where(e => e.Metadata.GetMetadata<HttpMethodMetadata>()?.HttpMethods.Contains("GET") == true)
            .Select(e => e.RoutePattern.RawText!.TrimStart('/'))
            .Where(raw => !SkippedRoutes.Keys.Any(k => raw.StartsWith(k, StringComparison.OrdinalIgnoreCase)))
            .Select(raw => "/" + FillRouteValues(raw, seeded)).Distinct();

    private static string FillRouteValues(string pattern, Seeded seeded) =>
        System.Text.RegularExpressions.Regex.Replace(pattern, @"\{\*?(\w+)(?::(\w+))?\??\}", m =>
            m.Groups[2].Value switch
            {
                "guid" => m.Groups[1].Value.Contains("task", StringComparison.OrdinalIgnoreCase) ? seeded.TaskId.ToString() : seeded.RunId.ToString(),
                "int" => "1",
                _ => m.Groups[1].Value.Equals("runId", StringComparison.OrdinalIgnoreCase) ? seeded.RunId.ToString() : "x",
            });

    private sealed record Seeded(Guid TaskId, Guid RunId);

    private async Task<Seeded> SeedSentinelsAsync(Microsoft.AspNetCore.Mvc.Testing.WebApplicationFactory<Program> app)
    {
        var taskId = Guid.NewGuid();
        await fx.DataSource.CreateCommand(
            $"INSERT INTO tasks (id, title, description, repo, loop_ref, status, created_at, updated_at) VALUES ('{taskId}', 't', 't', 'o/x', 'l@1', 'Running', now(), now())")
            .ExecuteNonQueryAsync();
        var runId = await TestRunSeed.InsertRunAsync(fx.DataSource, taskId);
        await fx.DataSource.CreateCommand(
            $"INSERT INTO factory_settings (key, value) VALUES ('github.factory_token', '{FactoryTokenSentinel}') ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value")
            .ExecuteNonQueryAsync();
        await TestRunSeed.UpsertCycleAsync(fx.DataSource, new Core.Models.RunCycle(
            runId, 1, "ok", null, null, "coder", null, null, 0, DateTime.UtcNow, DateTime.UtcNow, null,
            "{\"provider_env\":{\"MODEL_API_KEY\":\"" + ProviderEnvSentinel + "\"}}", "[]", null, null, null, 0));
        return new Seeded(taskId, runId);
    }

    private sealed class EnvScope : IDisposable
    {
        private readonly (string Name, string? Previous)[] _saved;

        public EnvScope(params (string Name, string Value)[] vars)
        {
            _saved = vars.Select(v => (v.Name, Environment.GetEnvironmentVariable(v.Name))).ToArray();
            foreach (var (name, value) in vars) Environment.SetEnvironmentVariable(name, value);
        }

        public void Dispose()
        {
            foreach (var (name, previous) in _saved) Environment.SetEnvironmentVariable(name, previous);
        }
    }
}
