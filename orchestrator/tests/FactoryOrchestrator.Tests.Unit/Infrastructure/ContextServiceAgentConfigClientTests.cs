using System.Net;
using System.Text.Json;
using FactoryOrchestrator.Infrastructure;
using Microsoft.Extensions.Caching.Memory;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.Infrastructure;

// Tracker #56: a context-service 500 was previously indistinguishable from
// "role has no provider configured" — GetRoleConfigAsync caught every
// exception, including EnsureSuccessStatusCode's, and returned null either
// way. That made a server outage read as a config mistake to the operator
// six steps into an incident before the real cause (a stale container
// serving a mismatched schema) was found.
public class ContextServiceAgentConfigClientTests
{
    [Fact]
    public async Task GetRoleConfigAsync_Throws_WhenContextServiceReturns500()
    {
        var handler = new FakeHttpHandler("upstream trace: schema mismatch", HttpStatusCode.InternalServerError);
        var httpClient = new HttpClient(handler) { BaseAddress = new Uri("http://context") };
        var client = new ContextServiceAgentConfigClient(
            httpClient, new MemoryCache(new MemoryCacheOptions()), NullLogger<ContextServiceAgentConfigClient>.Instance);

        var ex = await Assert.ThrowsAsync<HttpRequestException>(
            () => client.GetRoleConfigAsync("coder"));

        Assert.Contains("500", ex.Message);
        Assert.Contains("schema mismatch", ex.Message);
    }

    [Fact]
    public async Task GetRoleConfigAsync_ReturnsNull_WhenContextServiceReturns404()
    {
        var handler = new FakeHttpHandler("", HttpStatusCode.NotFound);
        var httpClient = new HttpClient(handler) { BaseAddress = new Uri("http://context") };
        var client = new ContextServiceAgentConfigClient(
            httpClient, new MemoryCache(new MemoryCacheOptions()), NullLogger<ContextServiceAgentConfigClient>.Instance);

        var result = await client.GetRoleConfigAsync("coder");

        Assert.Null(result);
    }

    [Fact]
    public async Task GetRoleConfigAsync_Throws_WhenContextServiceReturns200WithLiteralNullBody()
    {
        // A literal `null` JSON body on a 200 must not collapse into the same
        // null the 404 "unconfigured" path returns (tracker #56) -- that
        // reintroduces the exact ambiguity this class exists to remove.
        var handler = new FakeHttpHandler("null", HttpStatusCode.OK);
        var httpClient = new HttpClient(handler) { BaseAddress = new Uri("http://context") };
        var client = new ContextServiceAgentConfigClient(
            httpClient, new MemoryCache(new MemoryCacheOptions()), NullLogger<ContextServiceAgentConfigClient>.Instance);

        await Assert.ThrowsAsync<JsonException>(() => client.GetRoleConfigAsync("coder"));
    }

    [Fact]
    public async Task GetRoleConfigAsync_ReturnsConfig_WhenContextServiceReturns200()
    {
        const string json = """
        {
          "role": "coder",
          "display_name": "Coder",
          "system_prompt": "You write code.",
          "allowed_mcp_servers": [],
          "model": "test-model",
          "max_tokens": 8192,
          "timeout_seconds": 120,
          "is_active": true,
          "trigger_config": {},
          "provider": {
            "id": "local-llama",
            "agent_provider": "local-llama",
            "base_url": "http://llama:8080",
            "env_vars": {"OPENAI_API_KEY": "dummy"}
          }
        }
        """;

        var handler = new FakeHttpHandler(json, HttpStatusCode.OK);
        var httpClient = new HttpClient(handler) { BaseAddress = new Uri("http://context") };
        var client = new ContextServiceAgentConfigClient(
            httpClient, new MemoryCache(new MemoryCacheOptions()), NullLogger<ContextServiceAgentConfigClient>.Instance);

        var result = await client.GetRoleConfigAsync("coder");

        Assert.NotNull(result);
        Assert.Equal("coder", result!.Role);
        Assert.Equal("local-llama", result.Provider?.AgentProvider);
    }

    [Fact]
    public async Task GetRoleConfigAsync_ReadsSlimProfile_WithoutModelProviderOrTokenBudget()
    {
        // context-service dropped model, provider_id, max_tokens and allowed_mcp_servers from the
        // profile: what is absent must read as "not configured" (0 / empty), never as an invented default.
        const string json = """
        {
          "role": "reviewer",
          "display_name": "Reviewer",
          "system_prompt": "You review code.",
          "timeout_seconds": 240,
          "is_active": true,
          "trigger_config": { "on_pr_opened": true, "on_push": false }
        }
        """;
        var httpClient = new HttpClient(new FakeHttpHandler(json, HttpStatusCode.OK)) { BaseAddress = new Uri("http://context") };
        var client = new ContextServiceAgentConfigClient(
            httpClient, new MemoryCache(new MemoryCacheOptions()), NullLogger<ContextServiceAgentConfigClient>.Instance);

        var result = await client.GetRoleConfigAsync("reviewer");

        Assert.NotNull(result);
        Assert.Equal("You review code.", result!.SystemPrompt);
        Assert.Equal(240, result.TimeoutSeconds);
        Assert.True(result.TriggerConfig["on_pr_opened"]);
        Assert.False(result.TriggerConfig["on_push"]);
        Assert.Equal(0, result.MaxTokens);
        Assert.Equal("", result.Model);
        Assert.Empty(result.AllowedMcpServers);
        Assert.Null(result.Provider);
    }

    [Fact]
    public async Task GetRoleConfigAsync_TakesTheModelAndProvider_FromTheRolesBinding()
    {
        var handler = new RoutedHandler(new()
        {
            ["/agents/intake"] = """{"role": "intake", "system_prompt": "Ask."}""",
            ["/agents/intake/model-binding"] = """
                {"role": "intake", "model": "m1", "provider": {"id": "local-model", "agent_provider": "openai",
                 "base_url": "http://models:8081", "env_vars": {}, "available_models": [{"id": "m1", "context_window": 1000}]}}
                """,
        });
        var client = new ContextServiceAgentConfigClient(
            new HttpClient(handler) { BaseAddress = new Uri("http://context") },
            new MemoryCache(new MemoryCacheOptions()), NullLogger<ContextServiceAgentConfigClient>.Instance);

        var result = await client.GetRoleConfigAsync("intake");

        Assert.Equal("m1", result!.Model);
        Assert.Equal("local-model", result.Provider!.Id);
        Assert.Equal("http://models:8081", result.Provider.EnvVars["PI_BASE_URL"]);
    }

    private sealed class RoutedHandler(Dictionary<string, string> bodies) : HttpMessageHandler
    {
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken ct) =>
            Task.FromResult(bodies.TryGetValue(request.RequestUri!.AbsolutePath, out var body)
                ? new HttpResponseMessage(HttpStatusCode.OK) { Content = new StringContent(body, System.Text.Encoding.UTF8, "application/json") }
                : new HttpResponseMessage(HttpStatusCode.NotFound));
    }

    [Fact]
    public async Task ListRoleConfigsAsync_Throws_WhenContextServiceReturns500()
    {
        // Tracker #60: this previously caught every exception and returned [], so a
        // context-service outage rendered as "no roles configured" to
        // PhaseChangeRouter — the same lie tracker #56 removed from GetRoleConfigAsync.
        var handler = new FakeHttpHandler("upstream trace: pool exhausted", HttpStatusCode.InternalServerError);
        var httpClient = new HttpClient(handler) { BaseAddress = new Uri("http://context") };
        var client = new ContextServiceAgentConfigClient(
            httpClient, new MemoryCache(new MemoryCacheOptions()), NullLogger<ContextServiceAgentConfigClient>.Instance);

        var ex = await Assert.ThrowsAsync<HttpRequestException>(
            () => client.ListRoleConfigsAsync());

        Assert.Contains("500", ex.Message);
        Assert.Contains("pool exhausted", ex.Message);
    }

    [Fact]
    public async Task ListRoleConfigsAsync_ReturnsEmpty_WhenContextServiceReturns404()
    {
        var handler = new FakeHttpHandler("", HttpStatusCode.NotFound);
        var httpClient = new HttpClient(handler) { BaseAddress = new Uri("http://context") };
        var client = new ContextServiceAgentConfigClient(
            httpClient, new MemoryCache(new MemoryCacheOptions()), NullLogger<ContextServiceAgentConfigClient>.Instance);

        var result = await client.ListRoleConfigsAsync();

        Assert.Empty(result);
    }

    [Fact]
    public async Task ListRoleConfigsAsync_ReturnsEmpty_WhenContextServiceReturns200WithEmptyArray()
    {
        var handler = new FakeHttpHandler("[]", HttpStatusCode.OK);
        var httpClient = new HttpClient(handler) { BaseAddress = new Uri("http://context") };
        var client = new ContextServiceAgentConfigClient(
            httpClient, new MemoryCache(new MemoryCacheOptions()), NullLogger<ContextServiceAgentConfigClient>.Instance);

        var result = await client.ListRoleConfigsAsync();

        Assert.Empty(result);
    }
}

internal class FakeHttpHandler(string responseBody, HttpStatusCode statusCode) : HttpMessageHandler
{
    protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken ct)
    {
        return Task.FromResult(new HttpResponseMessage(statusCode)
        {
            Content = new StringContent(responseBody, System.Text.Encoding.UTF8, "application/json"),
        });
    }
}
