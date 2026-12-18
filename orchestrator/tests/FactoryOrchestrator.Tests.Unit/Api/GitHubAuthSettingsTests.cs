using System.Reflection;
using System.Text.Json;
using FactoryOrchestrator.Api.Controllers;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Infrastructure.GitHub;
using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.Mvc.Routing;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.Api;

// The GitHub credential is orchestrator env only: Studio can read which mode is active, never
// swap it or store a PAT (F-08), and the Actions token is read from config, never the database.
public sealed class GitHubAuthSettingsTests
{
    private const string EnvPat = "ghp_env_only_secret_987654";
    private static readonly JsonSerializerOptions CamelJson = new() { PropertyNamingPolicy = JsonNamingPolicy.CamelCase };

    private sealed class InMemorySettingsRepository : IFactorySettingsRepository
    {
        public Dictionary<string, string> Store { get; } = [];
        public Task<string?> GetAsync(string key, CancellationToken ct = default) => Task.FromResult(Store.GetValueOrDefault(key));
        public Task SetAsync(string key, string value, CancellationToken ct = default) { Store[key] = value; return Task.CompletedTask; }
        public Task<Dictionary<string, string>> GetAllAsync(CancellationToken ct = default) =>
            Task.FromResult(new Dictionary<string, string>(Store));
    }

    private static GitHubAppTokenProvider ProviderWith(Dictionary<string, string?> env) =>
        new(new HttpClient(), NullLogger<GitHubAppTokenProvider>.Instance, key => env.GetValueOrDefault(key));

    private static IConfiguration Config(params (string Key, string Value)[] values) =>
        new ConfigurationBuilder().AddInMemoryCollection(values.ToDictionary(v => v.Key, v => (string?)v.Value)).Build();

    private static IEnumerable<HttpMethodAttribute> SettingsRoutes() =>
        typeof(SettingsController).GetMethods(BindingFlags.Public | BindingFlags.Instance | BindingFlags.DeclaredOnly)
            .SelectMany(m => m.GetCustomAttributes<HttpMethodAttribute>());

    [Fact]
    public void PutGitHubAuth_Route_Is_Removed()
    {
        var putAuth = SettingsRoutes().Where(a => a.HttpMethods.Contains("PUT") && a.Template == "github-auth");

        Assert.Empty(putAuth);
    }

    [Fact]
    public void GetGitHubAuth_ReportsEnvModeOnly()
    {
        var provider = ProviderWith(new() { ["GITHUB_AUTH_MODE"] = "pat", ["GITHUB_TOKEN"] = EnvPat });
        var repo = new InMemorySettingsRepository();
        repo.Store["github.pat_token"] = "ghp_stale_row_that_must_be_ignored";
        var controller = new SettingsController(repo, NullLogger<SettingsController>.Instance, tokenProvider: provider);

        var json = JsonSerializer.Serialize(Assert.IsType<OkObjectResult>(controller.GetGitHubAuth()).Value, CamelJson);

        Assert.Contains("\"configuredMode\":\"pat\"", json);
        Assert.Contains("\"activeMode\":\"pat\"", json);
        Assert.Contains("\"hasEnvPat\":true", json);
        Assert.DoesNotContain("hasCustomPat", json);
        Assert.DoesNotContain(EnvPat, json);
    }

    [Fact]
    public async Task GetGitHubActions_ReportsOnlyWhetherTheEnvTokenIsSet()
    {
        var config = Config(("FACTORY_GITHUB_ACTIONS_TOKEN", "ghf_supersecret_ABCD"));
        var controller = new SettingsController(new InMemorySettingsRepository(), NullLogger<SettingsController>.Instance, configuration: config);

        var json = JsonSerializer.Serialize(Assert.IsType<OkObjectResult>(await controller.GetGitHubActions(CancellationToken.None)).Value);

        Assert.Contains("\"factoryTokenSet\":true", json);
        Assert.DoesNotContain("ghf_supersecret_ABCD", json);
        Assert.DoesNotContain("ABCD", json);
    }

    [Fact]
    public async Task GetGitHubActions_WithNoEnvToken_ReportsNotSet()
    {
        var controller = new SettingsController(new InMemorySettingsRepository(), NullLogger<SettingsController>.Instance, configuration: Config());

        var json = JsonSerializer.Serialize(Assert.IsType<OkObjectResult>(await controller.GetGitHubActions(CancellationToken.None)).Value);

        Assert.Contains("\"factoryTokenSet\":false", json);
    }

    [Fact]
    public async Task PutGitHubActions_WithAToken_IsRefusedAndNothingIsStored()
    {
        var repo = new InMemorySettingsRepository();
        var controller = new SettingsController(repo, NullLogger<SettingsController>.Instance, configuration: Config());

        var result = await controller.PutGitHubActions(
            new GitHubActionsSettingsRequest("https://f.test", "brand-new-token", "self-hosted"), CancellationToken.None);

        var refused = Assert.IsType<BadRequestObjectResult>(result);
        Assert.Contains("FACTORY_GITHUB_ACTIONS_TOKEN", refused.Value!.ToString());
        Assert.DoesNotContain("brand-new-token", refused.Value!.ToString());
        Assert.Empty(repo.Store);
    }

    [Fact]
    public async Task PutGitHubActions_WithoutAToken_StillSavesUrlAndRunnerLabel()
    {
        var repo = new InMemorySettingsRepository();
        var controller = new SettingsController(repo, NullLogger<SettingsController>.Instance, configuration: Config());

        await controller.PutGitHubActions(new GitHubActionsSettingsRequest("https://f.test", null, "gpu"), CancellationToken.None);

        Assert.Equal("https://f.test", repo.Store["github.factory_url"]);
        Assert.Equal("gpu", repo.Store["github.runner_label"]);
    }
}
